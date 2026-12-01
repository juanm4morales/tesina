#!/usr/bin/env python3
"""Generate compact LaTeX tables from the archived Mendoza balance evidence."""
import argparse
import hashlib
import json
import xml.etree.ElementTree as ET
from pathlib import Path

HERE = Path(__file__).resolve().parent
SOURCE = HERE / "fuentes"
EXPECTED_INPUTS = {
    "nets/Mendoza/mendoza_220k_balance.net.xml": "06222972799a5583f9d9846f69909e6a33cb01c06cc5e2f602c1511cf7671115",
    "nets/Mendoza/mendoza_220k_balance.taz.xml": "b80859cb6f162601dd4b7dc8599144e0bf2608dd38a5bc1ca5cd2e1236702e0a",
    "nets/Mendoza/mendoza_220k_balance.rou.xml": "917e1904329d6b84fece04766a4196eebae0fb2304a729944f5f52df2c00e0ca",
    "nets/Mendoza/mendoza_220k_balance_12h.sumocfg": "eba9d238efdfc98d732d00d0c60183f30340b8869f03583b14f0da02ff2d3ddc",
    "nets/Mendoza/mendoza_220k_balance_2h.sumocfg": "6d0922b1c9374b60b214e30d85efeb50dcb90d0f311af9620d22d3ac470b03cd",
    "nets/Mendoza/gran_mendoza2.add.xml": "fe96f276987b8f9ccd71736a76a8524eb948b192b2326221b92f4959749b8a38",
}


def load_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def verify(project=None):
    manifest = load_json(SOURCE / "manifest.json")
    validation = load_json(SOURCE / "validation.json")
    assert manifest["scenario"] == validation["scenario"] == "mendoza_220k_balance"
    assert manifest["sumo_version"].endswith("1.27.1")
    assert manifest["inputs_sha256"] == validation["inputs_sha256"] == EXPECTED_INPUTS
    for name, digest in (("mendoza_220k_balance_2h.sumocfg", EXPECTED_INPUTS["nets/Mendoza/mendoza_220k_balance_2h.sumocfg"]),
                         ("mendoza_220k_balance_12h.sumocfg", EXPECTED_INPUTS["nets/Mendoza/mendoza_220k_balance_12h.sumocfg"])):
        assert hashlib.sha256((SOURCE / name).read_bytes()).hexdigest() == digest
    assert validation["development_seed"] == 104729
    assert validation["new_confirmatory_seeds"] == [2026102001, 2026102002, 2026102003]
    assert len(validation["validation"]) == 6
    expected_case_hashes = {
        (row["seed"], row["horizon"]): row["sha256"] for row in validation["validation"]
    }
    expected_case_hashes.update({
        (104729, "2h"): manifest["validation"]["compact_2h"]["sha256"],
        (104729, "12h"): manifest["validation"]["compact_12h"]["sha256"],
    })
    config_hashes = load_json(SOURCE / "configs_sha256.json")

    cases = {}
    for seed, horizon in [(104729, "2h"), (104729, "12h")]+[
            (s, h) for s in validation["new_confirmatory_seeds"] for h in ("2h", "12h")]:
        data = load_json(SOURCE / "casos" / f"{seed}_{horizon}.json")
        case_path = SOURCE / "casos" / f"{seed}_{horizon}.json"
        assert hashlib.sha256(case_path.read_bytes()).hexdigest() == expected_case_hashes[(seed, horizon)]
        case = data["case"]
        assert case["seed"] == seed and case["horizon"] == horizon
        assert case["begin"] == (1800 if horizon == "2h" else 0)
        assert case["end"] == (9000 if horizon == "2h" else 43200)
        if seed != 104729:
            cfg_name = f"seed{seed}_{horizon}.sumocfg"
            cfg_path = SOURCE / "configs" / cfg_name
            assert hashlib.sha256(cfg_path.read_bytes()).hexdigest() == config_hashes[cfg_name]
            cfg = ET.parse(cfg_path).getroot()
            cfg_values = {element.tag: element.attrib["value"] for element in cfg.iter() if "value" in element.attrib}
            assert cfg_values["seed"] == str(seed)
            assert cfg_values["begin"] == str(case["begin"]) and cfg_values["end"] == str(case["end"])
            assert cfg_values["step-length"] == "1" and cfg_values["time-to-teleport"] == "300"
            assert cfg_values["max-num-teleports"] == "0" and cfg_values["collision.action"] == "warn"
        assert data["acceptance"] == "passed" and data["horizon_complete"]
        last = data["last"]
        loaded, inserted = int(last["loaded"]), int(last["inserted"])
        arrived, running, waiting = int(last["arrived"]), int(last["running"]), int(last["waiting"])
        assert loaded == inserted + waiting and inserted == arrived + running
        assert int(last["teleports"]) == int(last["collisions"]) == int(last["discarded"]) == 0
        assert abs(float(data["CR"]) - arrived / loaded) < 1e-12
        cases[(seed, horizon)] = data

    programs = load_json(SOURCE / "programas.json")
    topology = load_json(SOURCE / "topologia.json")
    assert topology["network_sha256"] == EXPECTED_INPUTS["nets/Mendoza/mendoza_220k_balance.net.xml"]
    assert {k: topology["net_element_counts"][k] for k in ("edge", "lane", "connection", "tlLogic")} == {
        "edge": 255, "lane": 554, "connection": 744, "tlLogic": 74}
    assert len(topology["taz_ids"]) == 37
    assert set(range(39)) - {int(taz) for taz in topology["taz_ids"]} == {6, 9}
    assert topology["route_element_counts"]["flow"] == 6204
    assert len(programs) == 74 and len({p["id"] for p in programs}) == 74
    assert sorted(p["id"] for p in programs) == topology["tls_ids"]
    for p in programs:
        assert sum(phase["duration"] for phase in p["phases"]) == 90
        assert all(len(phase["state"]) == len(p["phases"][0]["state"]) for phase in p["phases"])
        assert any("y" in phase["state"] and phase["duration"] == 5 for phase in p["phases"])
    if project is not None:
        project = project.resolve()
        for relpath, digest in EXPECTED_INPUTS.items():
            actual = hashlib.sha256((project / relpath).read_bytes()).hexdigest()
            assert actual == digest, f"SHA-256 mismatch: {relpath}"
        net = project / "nets/Mendoza/mendoza_220k_balance.net.xml"
        net_counts, actual_programs = {}, []
        for _, element in ET.iterparse(net, events=("end",)):
            net_counts[element.tag] = net_counts.get(element.tag, 0) + 1
            if element.tag == "tlLogic":
                actual_programs.append({
                    "id": element.attrib["id"],
                    "offset": int(element.attrib.get("offset", "0")),
                    "phases": [{"duration": int(phase.attrib["duration"]), "state": phase.attrib["state"]}
                               for phase in element.findall("phase")],
                })
        taz_ids = []
        for _, element in ET.iterparse(project / "nets/Mendoza/mendoza_220k_balance.taz.xml", events=("end",)):
            if element.tag == "taz":
                taz_ids.append(element.attrib["id"])
            element.clear()
        flow_count = 0
        for _, element in ET.iterparse(project / "nets/Mendoza/mendoza_220k_balance.rou.xml", events=("end",)):
            flow_count += element.tag == "flow"
            element.clear()
        assert {k: net_counts.get(k, 0) for k in ("edge", "lane", "connection", "tlLogic")} == {
            "edge": 255, "lane": 554, "connection": 744, "tlLogic": 74}
        assert not any(element.tag == "edge" and element.attrib["id"].startswith(":")
                       for _, element in ET.iterparse(net, events=("end",)))
        assert sorted(taz_ids, key=int) == topology["taz_ids"]
        assert flow_count == topology["route_element_counts"]["flow"] == 6204
        assert sorted(actual_programs, key=lambda p: p["id"]) == sorted(programs, key=lambda p: p["id"])
        print(f"--proyecto: 6 input hashes, XML topology, 74 TLS programs, 37 TAZ, {flow_count} flows verified.")
    return manifest, validation, cases, programs


def fmt(n):
    return f"{int(n):,}".replace(",", ".")


def decimal(value):
    return f"{value:.2f}".replace(".", ",")


def write(name, body):
    (HERE / name).write_text(body.rstrip() + "\n", encoding="utf-8")


def phase_sequence(phases):
    """Label each archived signal state without inferring it from duration."""
    result = []
    for phase in phases:
        state = phase["state"]
        if any(signal in "yY" for signal in state):
            kind = "A"
        elif any(signal in "gG" for signal in state):
            kind = "V"
        elif set(state) == {"r"}:
            kind = "R"
        else:
            raise ValueError(f"Unclassified signal state: {state}")
        result.append(r"\mbox{" + f"{kind}\\,{phase['duration']}" + "}")
    return "; ".join(result)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--proyecto", type=Path, help="marl-tlc root to verify input hashes and XML")
    args = parser.parse_args()
    manifest, validation, cases, programs = verify(args.proyecto)
    rows = [
        r"\begin{tabular}{@{}ll@{}}",
        r"\toprule",
        r"\textbf{Archivo (\texttt{nets/Mendoza/})} & \textbf{SHA-256} \\",
        r"\midrule",
    ]
    for path, digest in manifest["inputs_sha256"].items():
        assert path.startswith("nets/Mendoza/"), f"Prefijo inesperado: {path}"
        rel_name = path.removeprefix("nets/Mendoza/").replace("_", r"\_")
        rows.append(
            f"{{\\scriptsize\\texttt{{{rel_name}}}}} & {{\\scriptsize\\texttt{{{digest}}}}} \\\\"
        )
    rows.extend([r"\bottomrule", r"\end{tabular}"])
    write("tabla_entradas.tex", "\n".join(rows))

    options = []
    for case in ("2h", "12h"):
        cfg_path = SOURCE / f"mendoza_220k_balance_{case}.sumocfg"
        cfg = ET.parse(cfg_path).getroot()
        vals = {element.tag: element.attrib["value"] for element in cfg.iter() if "value" in element.attrib}
        options.append((case, vals))
    opts = [
        r"\begin{tabular}{@{}lcc@{}}",
        r"\toprule",
        r"\textbf{Opción} & \textbf{2\,h} & \textbf{12\,h} \\",
        r"\midrule",
        f"Inicio $t$ (s) & {options[0][1]['begin']} & {options[1][1]['begin']} \\\\",
        f"Fin $t$ (s) & {options[0][1]['end']} & {options[1][1]['end']} \\\\",
        f"Paso (s) & {options[0][1]['step-length']} & {options[1][1]['step-length']} \\\\",
        f"Umbral de teletransporte (s) & {options[0][1]['time-to-teleport']} & {options[1][1]['time-to-teleport']} \\\\",
        f"Máximo de teletransportes & {options[0][1]['max-num-teleports']} & {options[1][1]['max-num-teleports']} \\\\",
        f"Acción ante colisión & \\texttt{{{options[0][1]['collision.action']}}} & \\texttt{{{options[1][1]['collision.action']}}} \\\\",
        f"Semilla de desarrollo & {options[0][1]['seed']} & {options[1][1]['seed']} \\\\",
        f"Asignación de zonas & \\texttt{{{options[0][1]['junction-taz']}}} & \\texttt{{{options[1][1]['junction-taz']}}} \\\\",
        r"\bottomrule",
        r"\end{tabular}",
    ]
    assert options[0][1] == options[1][1] | {"begin": "1800", "end": "9000"}
    write("tabla_opciones.tex", "\n".join(opts))

    cases_header = (
        r"\begin{tabular}{@{}lrrrrrrc@{}}" + "\n"
        r"\toprule" + "\n"
        r"\textbf{Semilla} & \textbf{\boldmath$N_L$} & \textbf{\boldmath$N_I$} & "
        r"\textbf{\boldmath$N_A$} & \textbf{\boldmath$N_R$} & \textbf{\boldmath$N_W$} & "
        r"\textbf{CR} & \textbf{TP/Col./Desc.} \\" + "\n"
        r"\midrule" + "\n"
    )
    for horizon in ("2h", "12h"):
        cases_tex = cases_header
        for seed in (104729, *validation["new_confirmatory_seeds"]):
            d = cases[(seed, horizon)]
            x = d["last"]
            cases_tex += (
                f"{seed} & {fmt(x['loaded'])} & {fmt(x['inserted'])} & "
                f"{fmt(x['arrived'])} & {fmt(x['running'])} & {fmt(x['waiting'])} & "
                f"{decimal(float(d['CR'])*100)}\\,\\% & 0/0/0 \\\\\n"
            )
        cases_tex += r"\bottomrule" + "\n" + r"\end{tabular}"
        write(f"tabla_casos_{horizon}.tex", cases_tex)

    summary = [
        r"\begin{tabular}{@{}lrrrr@{}}",
        r"\toprule",
        r"\textbf{Ventana} & \textbf{\boldmath$n$} & \textbf{Media \boldmath$N_A$} & \textbf{CR medio} & \textbf{Rango \boldmath$N_W$} \\",
        r"\midrule",
    ]
    for horizon in ("2h", "12h"):
        subset = [cases[(s, horizon)] for s in validation["new_confirmatory_seeds"]]
        arrivals = [int(d["last"]["arrived"]) for d in subset]
        cr = [float(d["CR"]) for d in subset]
        waiting = [int(d["last"]["waiting"]) for d in subset]
        horizon_lbl = horizon.replace("h", r"\,h")
        summary.append(
            f"{horizon_lbl} & 3 & {fmt(round(sum(arrivals)/3))} & "
            f"{decimal(sum(cr)/3*100)}\\,\\% & {fmt(min(waiting))}--{fmt(max(waiting))} \\\\"
        )
    summary.extend([r"\bottomrule", r"\end{tabular}"])
    write("tabla_sintesis.tex", "\n".join(summary))

    header_row = (
        r"\textbf{N.º} & \multicolumn{1}{l}{\textbf{ID}} & "
        r"\textbf{Desfase (s)} & \textbf{Secuencia de estados y duraciones (s)} \\"
    )
    prog_lines = [
        r"{\singlespacing\footnotesize\renewcommand{\arraystretch}{1.08}\setlength{\tabcolsep}{4pt}",
        r"\begin{longtable}{@{}r >{\scriptsize\ttfamily}l r l@{}}",
        r"\caption{Programas semafóricos históricos de 5\,s de los 74 controladores de Mendoza.}\label{tab:mendoza_programas_balance} \\",
        r"\toprule",
        header_row,
        r"\midrule",
        r"\endfirsthead",
        r"\multicolumn{4}{@{}l}{\small\textit{Tabla \thetable{} (continuación)}} \\[2pt]",
        r"\toprule",
        header_row,
        r"\midrule",
        r"\endhead",
        r"\midrule",
        r"\multicolumn{4}{r@{}}{\footnotesize\textit{Continúa en la página siguiente}} \\",
        r"\endfoot",
        r"\bottomrule",
        r"\endlastfoot",
    ]
    for num, p in enumerate(programs, start=1):
        seq = phase_sequence(p["phases"])
        pid = p["id"].replace("_", r"\_")
        prog_lines.append(f"{num} & {pid} & {p['offset']} & {seq} \\\\")
        if num % 5 == 0 and num != len(programs):
            prog_lines.append(r"\addlinespace[3pt]")
    prog_lines.extend([r"\end{longtable}", r"}"])
    write("tabla_programas.tex", "\n".join(prog_lines))
    print("Mendoza balance tables generated; 8 cases, 74 controllers, input hashes and balances verified.")


if __name__ == "__main__":
    main()
