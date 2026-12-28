import json
import time
from datetime import datetime, timezone
import requests

TIMEOUT = 15
HEADERS = {"User-Agent": "TugaQuake-DataAggregator/2.0"}


def guardar_json(nome_ficheiro, dados):
    with open(nome_ficheiro, "w", encoding="utf-8") as f:
        json.dump(dados, f, ensure_ascii=False, indent=2)


def obter_sismos():
    fontes = [
        ("Continente/Madeira", "https://api.ipma.pt/open-data/observation/seismic/7.json"),
        ("Açores", "https://api.ipma.pt/open-data/observation/seismic/3.json"),
    ]
    todos = []
    vistas = set()

    for regiao, url in fontes:
        r = requests.get(url, headers=HEADERS, timeout=TIMEOUT)
        r.raise_for_status()
        for item in r.json().get("data", []):
            try:
                mag = float(item.get("magnitud", -99))
            except (ValueError, TypeError):
                mag = -99.0

            if mag <= -90:
                continue

            ev_id = item.get("sismoId") or f"{item.get('time')}_{item.get('lat')}_{item.get('lon')}"
            if ev_id in vistas:
                continue
            vistas.add(ev_id)

            todos.append({
                "id": ev_id,
                "regiao_ipma": regiao,
                "hora_utc": item.get("time"),
                "magnitude": mag,
                "tipo_mag": item.get("magType") or "L",
                "profundidade_km": item.get("depth"),
                "latitude": float(item.get("lat")),
                "longitude": float(item.get("lon")),
                "local": item.get("local") or item.get("obsRegion"),
                "regiao_obs": item.get("obsRegion"),
                "sentido": bool(item.get("sensed")),
                "grau_intensidade": item.get("degree"),
                "shakemap_url": item.get("shakemapref") or None,
                "fonte": "IPMA"
            })

    todos.sort(key=lambda x: x["hora_utc"] or "", reverse=True)
    return todos[:60]


def obter_avisos_meteo():
    url = "https://api.ipma.pt/open-data/forecast/warnings/warnings_www.json"
    r = requests.get(url, headers=HEADERS, timeout=TIMEOUT)
    r.raise_for_status()

    ativos = []
    for av in r.json():
        nivel = av.get("awarenessLevelID", "green")
        if nivel == "green":
            continue
        ativos.append({
            "area": av.get("idAreaAviso"),
            "tipo": av.get("awarenessTypeName"),
            "nivel": nivel,
            "inicio": av.get("startTime"),
            "fim": av.get("endTime"),
            "texto": av.get("text", "").strip()
        })
    return ativos


def obter_ocorrencias_protecao_civil():
    url = "https://api.fogos.pt/v2/incidents/active?all=1"
    r = requests.get(url, headers=HEADERS, timeout=TIMEOUT)
    r.raise_for_status()

    incendios = []
    outras_relevantes = []

    for item in r.json().get("data", []):
        if not item.get("active", True):
            continue

        registo = {
            "id": item.get("id"),
            "data": item.get("date"),
            "hora": item.get("hour"),
            "distrito": item.get("district"),
            "concelho": item.get("concelho"),
            "freguesia": item.get("freguesia"),
            "localidade": item.get("localidade") or item.get("location"),
            "natureza": item.get("natureza"),
            "estado": item.get("status"),
            "estado_cor": item.get("statusColor"),
            "importante": bool(item.get("important")),
            "latitude": item.get("lat"),
            "longitude": item.get("lng"),
            "meios": {
                "operacionais": item.get("man", 0),
                "terrestres": item.get("terrain", 0),
                "aereos": item.get("aerial", 0),
                "aquaticos": item.get("meios_aquaticos", 0)
            }
        }

        kind = item.get("kind", "")
        if item.get("isFire") or kind in ("forestFire", "urbanFire", "otherFire"):
            incendios.append(registo)
        elif item.get("important") or item.get("natureza") in ("Cheia", "Movimento de massa", "Situação Crítica"):
            outras_relevantes.append(registo)

    return incendios, outras_relevantes


def verificar_endpoint(nome, url, status_dict):
    t0 = time.time()
    try:
        r = requests.get(url, headers=HEADERS, timeout=TIMEOUT)
        r.raise_for_status()
        status_dict[nome] = {"estado": "ONLINE", "latencia_ms": round((time.time() - t0) * 1000)}
    except Exception as e:
        status_dict[nome] = {"estado": "OFFLINE", "erro": str(e)}


def main():
    agora_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    status = {
        "ultima_atualizacao_utc": agora_utc,
        "servicos": {}
    }

    t0 = time.time()
    try:
        sismos = obter_sismos()
        guardar_json("sismos.json", {"atualizado_em": agora_utc, "total": len(sismos), "dados": sismos})
        status["servicos"]["ipma_sismos"] = {"estado": "ONLINE", "latencia_ms": round((time.time() - t0) * 1000)}
    except Exception as e:
        status["servicos"]["ipma_sismos"] = {"estado": "OFFLINE", "erro": str(e)}

    t0 = time.time()
    try:
        avisos = obter_avisos_meteo()
        guardar_json("avisos_meteo.json", {"atualizado_em": agora_utc, "total": len(avisos), "dados": avisos})
        status["servicos"]["ipma_avisos"] = {"estado": "ONLINE", "latencia_ms": round((time.time() - t0) * 1000)}
    except Exception as e:
        status["servicos"]["ipma_avisos"] = {"estado": "OFFLINE", "erro": str(e)}

    t0 = time.time()
    try:
        incendios, relevantes = obter_ocorrencias_protecao_civil()
        guardar_json("incendios.json", {
            "atualizado_em": agora_utc,
            "total_incendios": len(incendios),
            "total_outras_relevantes": len(relevantes),
            "incendios": incendios,
            "outras_relevantes": relevantes
        })
        status["servicos"]["fogos_pt"] = {"estado": "ONLINE", "latencia_ms": round((time.time() - t0) * 1000)}
    except Exception as e:
        status["servicos"]["fogos_pt"] = {"estado": "OFFLINE", "erro": str(e)}

    outros_servicos = {
        "ipma_mar": "https://api.ipma.pt/open-data/forecast/oceanography/daily/hp-daily-sea-forecast-day0.json",
        "ipma_rcm": "https://api.ipma.pt/open-data/forecast/meteorology/rcm/rcm-d0.json",
        "ipma_uv": "https://api.ipma.pt/open-data/forecast/meteorology/uv/uv.json",
        "ipma_estacoes": "https://api.ipma.pt/open-data/observation/meteorology/stations/observations.json"
    }
    for nome, url in outros_servicos.items():
        verificar_endpoint(nome, url, status["servicos"])

    guardar_json("status.json", status)
    print("Feeds e estado do COTQ atualizados com sucesso!")


if __name__ == "__main__":
    main()
