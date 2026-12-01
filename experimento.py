#!/usr/bin/env python3
"""
Experimento: List comprehension vs. Generator expression (Grupo 7)
Revisão 2: instrumentação incremental auditável (CPython 3.12.10).

Modos de execução:
  1) Piloto completo (aquecimento + amostra de 2 repetições):
     python experimento.py --modo piloto

  2) Coleta oficial - Fase de Tempo (processo dedicado):
     python experimento.py --modo tempo [--warmup]

  3) Coleta oficial - Fase de Memória (processo dedicado):
     python experimento.py --modo validar-memoria --saida diagnostico_memoria
     python experimento.py --modo memoria --saida resultados_memoria_revisada --validacao diagnostico_memoria/validacao_memoria.json --ambiente-original resultados_oficiais/ambiente.json

Obs.: Use --sem-pausa apenas para testes rápidos de sintaxe (nunca na coleta válida).
"""

import argparse
import csv
import ctypes
import datetime as dt
import gc
import hashlib
import shutil
import json
import os
import platform
import random
import statistics
import subprocess
import sys
import time
import tracemalloc
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple


# ==============================================================================
# 1. CONSTANTES DO PROTOCOLO EXPERIMENTAL
# ==============================================================================

SEED_DADOS = 42
SEED_CRONOGRAMA_TEMPO = 7
SEED_CRONOGRAMA_MEMORIA = 8

NIVEIS = {
    1: 100_000,
    2: 1_000_000,
    3: 5_000_000,
}

NIVEL_ROBUSTEZ = 2  # n = 1.000.000
REPETICOES_OFICIAIS = 5
REPETICOES_PILOTO_BLOCOS = 2
EXECUCOES_PILOTO_AQUECIMENTO = 10
PAUSA_ENTRE_OBSERVACOES_S = 1.0

REVISAO_MEMORIA = "2-incremental"
COLUNAS_CSV = [
    "run_id",
    "fase",
    "tipo_medicao",
    "bloco",
    "tratamento",
    "nivel",
    "n_elementos",
    "condicao_reuso",
    "repeticao",
    "ordem_no_bloco",
    "ordem_global",
    "aquecimento",
    "tempo_ns",
    "pico_mem_bytes",
    "memoria_base_bytes",
    "memoria_pico_bytes",
    "checksum",
    "seed_dados",
    "timestamp",
    "python_version",
    "observacoes",
]


# ==============================================================================
# 2. TRATAMENTOS (A: List Comprehension | B: Generator Expression)
# ==============================================================================

def tratamento_a_c1(dados: List[int]) -> int:
    """Tratamento A, Condição C1 (1 consumo): list comprehension materializada."""
    return sum([x * x for x in dados])


def tratamento_b_c1(dados: List[int]) -> int:
    """Tratamento B, Condição C1 (1 consumo): generator expression sob demanda."""
    return sum(x * x for x in dados)


def tratamento_a_c2(dados: List[int]) -> Tuple[int, int, int]:
    """Tratamento A, Condição C2 (3 consumos): materializa 1 vez, percorre 3 vezes."""
    q = [x * x for x in dados]
    return (sum(q), max(q), min(q))


def tratamento_b_c2(dados: List[int]) -> Tuple[int, int, int]:
    """Tratamento B, Condição C2 (3 consumos): 3 geradores independentes."""
    return (
        sum(x * x for x in dados),
        max(x * x for x in dados),
        min(x * x for x in dados),
    )


FUNCOES_TRATAMENTO: Dict[Tuple[str, str], Callable[[List[int]], object]] = {
    ("A", "C1"): tratamento_a_c1,
    ("B", "C1"): tratamento_b_c1,
    ("A", "C2"): tratamento_a_c2,
    ("B", "C2"): tratamento_b_c2,
}


# ==============================================================================
# 3. AMBIENTE, WORKLOAD E EQUIVALÊNCIA FUNCIONAL
# ==============================================================================

def obter_commit_git() -> str:
    try:
        res = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            capture_output=True,
            text=True,
            check=True,
        )
        return res.stdout.strip()
    except Exception:
        return "nao_versionado"


def ambiente_atual() -> Dict[str, object]:
    return {
        "timestamp_coleta": dt.datetime.now().isoformat(),
        "sistema_operacional": platform.platform(),
        "os_name": os.name,
        "processador": platform.processor(),
        "arquitetura": platform.machine(),
        "nucleos_logicos": os.cpu_count(),
        "python_version": sys.version,
        "python_implementation": platform.python_implementation(),
        "c_long_bits": ctypes.sizeof(ctypes.c_long) * 8,
        "int_info": {
            "bits_per_digit": sys.int_info.bits_per_digit,
            "sizeof_digit": sys.int_info.sizeof_digit,
        },
        "git_commit": obter_commit_git(),
        "sha256_experimento": hash_codigo(),
        "revisao_memoria": REVISAO_MEMORIA,
    }

def hash_codigo() -> str:
    return hashlib.sha256(Path(__file__).read_bytes()).hexdigest()

def registrar_ambiente(pasta_saida: Path) -> Dict[str, object]:
    info = ambiente_atual()
    caminho = pasta_saida / "ambiente.json"
    with caminho.open("x", encoding="utf-8") as f:
        json.dump(info, f, indent=2, ensure_ascii=False)

    return info


def gerar_workloads(niveis_necessarios: List[int]) -> Dict[int, List[int]]:
    """Gera listas de inteiros pseudoaleatórios em [0, 10^6) com semente fixa."""
    rng = random.Random(SEED_DADOS)
    workloads: Dict[int, List[int]] = {}
    for nivel in sorted(niveis_necessarios):
        n = NIVEIS[nivel]
        print(f"[Workload] Gerando lista para Nível {nivel} (n = {n:,})...")
        workloads[nivel] = [rng.randrange(0, 1_000_000) for _ in range(n)]
    return workloads


def verificar_equivalencia_funcional(workloads: Dict[int, List[int]]) -> Dict[Tuple[int, str], str]:
    """Confere A(d) == B(d) antes de qualquer medição e retorna os checksums."""
    checksums: Dict[Tuple[int, str], str] = {}
    for nivel, dados in workloads.items():
        for condicao in ("C1", "C2"):
            res_a = FUNCOES_TRATAMENTO[("A", condicao)](dados)
            res_b = FUNCOES_TRATAMENTO[("B", condicao)](dados)
            if res_a != res_b:
                raise RuntimeError(
                    f"Divergência funcional detectada no Nível {nivel} ({condicao}): "
                    f"A={res_a} != B={res_b}"
                )
            checksums[(nivel, condicao)] = str(res_a)
    print("[Verificação] Equivalência funcional A(d) == B(d) confirmada para todas as configurações.")
    return checksums


# ==============================================================================
# 4. GERAÇÃO DO CRONOGRAMA PAREADO E BALANCEADO
# ==============================================================================

def gerar_cronograma(
    seed_ordem: int,
    repeticoes: int,
    incluir_robustez: bool = True,
) -> List[Dict[str, object]]:
    """
    Constrói blocos pareados (A e B) com ordem alternada balanceada e embaralha
    os blocos com semente fixa.
    """
    blocos: List[Dict[str, object]] = []

    # Fase principal: Níveis 1, 2 e 3 (Condição C1)
    for nivel in (1, 2, 3):
        for rep in range(1, repeticoes + 1):
            # Níveis 1 e 3 começam com AB; Nível 2 começa com BA
            inicia_com_a = (rep % 2 == 1) if nivel in (1, 3) else (rep % 2 == 0)
            par = ("A", "B") if inicia_com_a else ("B", "A")
            blocos.append(
                {
                    "bloco_id": f"P-N{nivel}-C1-R{rep}",
                    "fase": "principal",
                    "nivel": nivel,
                    "condicao_reuso": "C1",
                    "repeticao": rep,
                    "par": par,
                }
            )

    # Fase de robustez: Nível 2, Condições R-C1 e R-C2
    if incluir_robustez:
        for condicao in ("C1", "C2"):
            for rep in range(1, repeticoes + 1):
                inicia_com_a = (rep % 2 == 1) if condicao == "C1" else (rep % 2 == 0)
                par = ("A", "B") if inicia_com_a else ("B", "A")
                blocos.append(
                    {
                        "bloco_id": f"R-N{NIVEL_ROBUSTEZ}-{condicao}-R{rep}",
                        "fase": "robustez",
                        "nivel": NIVEL_ROBUSTEZ,
                        "condicao_reuso": condicao,
                        "repeticao": rep,
                        "par": par,
                    }
                )

    rng = random.Random(seed_ordem)
    rng.shuffle(blocos)

    execucoes: List[Dict[str, object]] = []
    ordem_global = 0
    for bloco in blocos:
        for ordem_no_bloco, tratamento in enumerate(bloco["par"], start=1):
            ordem_global += 1
            execucoes.append(
                {
                    "fase": bloco["fase"],
                    "bloco": bloco["bloco_id"],
                    "tratamento": tratamento,
                    "nivel": bloco["nivel"],
                    "n_elementos": NIVEIS[bloco["nivel"]],
                    "condicao_reuso": bloco["condicao_reuso"],
                    "repeticao": bloco["repeticao"],
                    "ordem_no_bloco": ordem_no_bloco,
                    "ordem_global": ordem_global,
                    "aquecimento": False,
                }
            )

    return execucoes


# ==============================================================================
# 5. EXECUÇÃO DE MEDIÇÃO ISOLADA (TEMPO OU MEMÓRIA)
# ==============================================================================

def medir_tempo(func: Callable[[List[int]], object], dados: List[int]) -> int:
    """Mede apenas o tempo de execução em nanossegundos (sem tracemalloc)."""
    gc.collect()
    t0 = time.perf_counter_ns()
    _ = func(dados)
    t1 = time.perf_counter_ns()
    return t1 - t0


def medir_memoria(func: Callable[[List[int]], object], dados: List[int]) -> Tuple[int, int, int, object]:
    """Retorna base, pico rastreado, pico incremental e resultado da função.

    O workload já existe antes de start(). O pico inclui pequeno overhead
    da instrumentação; não é RSS, nem soma de todas as alocações.
    """
    if tracemalloc.is_tracing():
        raise RuntimeError("Rastreamento externo ativo; desative PYTHONTRACEMALLOC/-X tracemalloc.")
    gc.collect()
    tracemalloc.start()
    try:
        base = tracemalloc.get_traced_memory()[0]
        tracemalloc.reset_peak()
        resultado = func(dados)
        pico = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    incremental = pico - base
    if incremental < 0:
        raise RuntimeError("Pico inferior à linha de base.")
    return base, pico, incremental, resultado


def validar_instrumentacao(pasta_saida: Path, ambiente: dict) -> None:
    """Controles técnicos, não observações oficiais. Nenhuma correção ad hoc."""
    registros = []
    dados = list(range(1000))
    controles = [("sem_operacao", lambda d: None),
                 ("alocacao_conhecida_64KiB", lambda d: bytearray(65536))]
    for (trat, cond), func in FUNCOES_TRATAMENTO.items():
        controles.append((f"{trat}-{cond}", func))
    esperado_c1 = sum(x*x for x in dados)
    esperado_c2 = (esperado_c1, (len(dados)-1)**2, 0)
    for nome, func in controles:
        for rep in range(1, 4):
            base, pico, inc, resultado = medir_memoria(func, dados)
            if nome == "alocacao_conhecida_64KiB":
                if len(resultado) != 65536 or inc < 65536:
                    raise RuntimeError("Controle de alocação conhecida falhou.")
            elif nome.endswith("C1") or nome.endswith("C2"):
                esperado = esperado_c1 if nome.endswith("C1") else esperado_c2
                if resultado != esperado:
                    raise RuntimeError(f"Controle funcional falhou: {nome}.")
            registros.append(dict(controle=nome, repeticao=rep, memoria_base_bytes=base,
                                  memoria_pico_bytes=pico, pico_mem_bytes=inc))
    documento = dict(status="aprovado", revisao=REVISAO_MEMORIA,
                     sha256_experimento=hash_codigo(), ambiente=ambiente,
                     registros=registros,
                     nota="Controle sem operação estima overhead; não é subtraído dos tratamentos.")
    with (pasta_saida / "validacao_memoria.json").open("x", encoding="utf-8") as f:
        json.dump(documento, f, indent=2, ensure_ascii=False)
    print("Validação técnica aprovada. Confira os registros e preserve o JSON antes da coleta.")


CHAVES_AMBIENTE = ("sistema_operacional", "os_name", "processador", "arquitetura",
                   "nucleos_logicos", "python_version", "python_implementation", "c_long_bits", "int_info")


def conferir_validacao(caminho: Path, ambiente: dict) -> None:
    doc = json.loads(caminho.read_text(encoding="utf-8"))
    if doc.get("status") != "aprovado" or doc.get("revisao") != REVISAO_MEMORIA or doc.get("sha256_experimento") != hash_codigo():
        raise RuntimeError("Validação ausente, incompatível ou anterior à versão atual do código.")
    if any(doc["ambiente"].get(k) != ambiente.get(k) for k in CHAVES_AMBIENTE):
        raise RuntimeError("Ambiente da validação diverge do ambiente atual.")
    if platform.python_implementation() != "CPython" or platform.python_version() != "3.12.10":
        raise RuntimeError("A coleta oficial exige CPython 3.12.10, como no protocolo.")


def executar_sessao_medicao(
    tipo_medicao: str,
    cronograma: List[Dict[str, object]],
    workloads: Dict[int, List[int]],
    checksums: Dict[Tuple[int, str], str],
    arquivo_csv: Path,
    pausa_s: float,
    incluir_warmup: bool = False,
) -> None:
    """Executa uma sessão completa de medição e persiste linha a linha no CSV."""
    if arquivo_csv.exists():
        raise FileExistsError(
            f"O arquivo '{arquivo_csv}' já existe. Remova-o ou mova-o antes de rodar "
            "para evitar sobrescrita acidental dos dados brutos."
        )

    py_ver = platform.python_version()
    fila: List[Dict[str, object]] = []

    # Insere execuções de warm-up antes dos blocos oficiais, caso ativado
    if incluir_warmup:
        for nivel in sorted(workloads.keys()):
            for tratamento in ("A", "B"):
                fila.append(
                    {
                        "fase": "aquecimento",
                        "bloco": f"WARMUP-N{nivel}-{tratamento}",
                        "tratamento": tratamento,
                        "nivel": nivel,
                        "n_elementos": NIVEIS[nivel],
                        "condicao_reuso": "C1",
                        "repeticao": 0,
                        "ordem_no_bloco": 1,
                        "ordem_global": 0,
                        "aquecimento": True,
                    }
                )

    fila.extend(cronograma)
    total = len(fila)

    with arquivo_csv.open("x", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=COLUNAS_CSV)
        writer.writeheader()
        f.flush()

        for run_id, item in enumerate(fila, start=1):
            nivel = int(item["nivel"])
            tratamento = str(item["tratamento"])
            condicao = str(item["condicao_reuso"])
            func = FUNCOES_TRATAMENTO[(tratamento, condicao)]
            dados = workloads[nivel]

            tempo_ns: Optional[int] = None
            pico_mem: Optional[int] = None
            base_mem = pico_rastreado = None
            checksum = checksums[(nivel, condicao)]
            ocorrencia = ""

            if tipo_medicao == "tempo":
                tempo_ns = medir_tempo(func, dados)
            elif tipo_medicao == "memoria":
                base_mem, pico_rastreado, pico_mem, resultado = medir_memoria(func, dados)
                checksum = str(resultado)  # validação fora da janela de rastreamento
                if checksum != checksums[(nivel, condicao)]:
                    ocorrencia = "Divergência funcional na chamada medida"
                del resultado
            else:
                raise ValueError(f"Tipo de medição inválido: {tipo_medicao}")

            registro = {
                "run_id": run_id,
                "fase": item["fase"],
                "tipo_medicao": tipo_medicao,
                "bloco": item["bloco"],
                "tratamento": tratamento,
                "nivel": nivel,
                "n_elementos": item["n_elementos"],
                "condicao_reuso": condicao,
                "repeticao": item["repeticao"],
                "ordem_no_bloco": item["ordem_no_bloco"],
                "ordem_global": item["ordem_global"],
                "aquecimento": item["aquecimento"],
                "tempo_ns": tempo_ns if tempo_ns is not None else "",
                "pico_mem_bytes": pico_mem if pico_mem is not None else "",
                "memoria_base_bytes": base_mem if base_mem is not None else "",
                "memoria_pico_bytes": pico_rastreado if pico_rastreado is not None else "",
                "checksum": checksum,
                "seed_dados": SEED_DADOS,
                "timestamp": dt.datetime.now().isoformat(),
                "python_version": py_ver,
                "observacoes": ocorrencia,
            }

            writer.writerow(registro)
            f.flush()
            if ocorrencia:
                raise RuntimeError(f"{ocorrencia}; observação preservada no CSV.")

            valor_str = (
                f"{tempo_ns / 1e6:.3f} ms"
                if tempo_ns is not None
                else f"{pico_mem / (1024 * 1024):.4f} MiB"
            )
            print(
                f"[{tipo_medicao.upper()} {run_id:03d}/{total:03d}] "
                f"{item['bloco']} | Trat={tratamento} | Nível={nivel} ({condicao}) -> {valor_str}"
            )

            if pausa_s > 0 and run_id < total:
                time.sleep(pausa_s)


# ==============================================================================
# 6. PILOTO DE AQUECIMENTO (10 EXECUÇÕES CONSECUTIVAS + REGRA 3*MAD / 5%)
# ==============================================================================

def executar_piloto_aquecimento(
    workloads: Dict[int, List[int]],
    pasta_saida: Path,
    pausa_s: float,
) -> bool:
    """
    Executa 10 passadas consecutivas por (nível, tratamento) para avaliar o
    comportamento da 1ª execução segundo a regra max(3*MAD, 0.05*mediana).
    """
    print("\n=== INICIANDO PILOTO DE AQUECIMENTO (10 execuções/célula) ===")
    arquivo_csv = pasta_saida / "piloto_aquecimento.csv"
    disparos_sistematicos = 0
    resumo_celulas = []

    with arquivo_csv.open("x", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["nivel", "n_elementos", "tratamento", "execucao", "tempo_ns"])

        for nivel in sorted(workloads.keys()):
            dados = workloads[nivel]
            for tratamento in ("A", "B"):
                func = FUNCOES_TRATAMENTO[(tratamento, "C1")]
                tempos: List[int] = []

                for idx in range(1, EXECUCOES_PILOTO_AQUECIMENTO + 1):
                    t_ns = medir_tempo(func, dados)
                    tempos.append(t_ns)
                    writer.writerow([nivel, NIVEIS[nivel], tratamento, idx, t_ns])
                    f.flush()
                    if pausa_s > 0:
                        time.sleep(pausa_s)

                primeiro = tempos[0]
                demais = tempos[1:]
                mediana = statistics.median(demais)
                mad = statistics.median([abs(t - mediana) for t in demais])
                limiar = max(3.0 * mad, 0.05 * mediana)
                desvio = abs(primeiro - mediana)
                disparou = desvio > limiar

                if disparou:
                    disparos_sistematicos += 1

                resumo_celulas.append(
                    {
                        "nivel": nivel,
                        "tratamento": tratamento,
                        "t1_ms": round(primeiro / 1e6, 3),
                        "mediana_2_10_ms": round(mediana / 1e6, 3),
                        "mad_ms": round(mad / 1e6, 3),
                        "limiar_ms": round(limiar / 1e6, 3),
                        "disparou": disparou,
                    }
                )

    print("\n--- Resumo do Piloto de Aquecimento ---")
    for r in resumo_celulas:
        status = "DISPAROU" if r["disparou"] else "OK"
        print(
            f"Nível {r['nivel']} | Trat {r['tratamento']}: "
            f"t1={r['t1_ms']} ms | med(2..10)={r['mediana_2_10_ms']} ms | "
            f"MAD={r['mad_ms']} ms | limiar={r['limiar_ms']} ms -> [{status}]"
        )

    precisa_warmup = disparos_sistematicos >= 2
    print(
        f"\nDecisão sugerida pela regra (disparos={disparos_sistematicos}/6): "
        f"{'INCLUIR WARM-UP (--warmup)' if precisa_warmup else 'NÃO DESCARTAR / SEM WARM-UP'}"
    )
    return precisa_warmup


# ==============================================================================
# 7. PONTO DE ENTRADA (CLI)
# ==============================================================================

def main() -> None:
    parser = argparse.ArgumentParser(
        description="Executor do experimento List comprehension vs. Generator expression."
    )
    parser.add_argument(
        "--modo",
        choices=["piloto", "tempo", "memoria", "validar-memoria"],
        required=True,
        help="Modo de execução: 'piloto', 'tempo' (oficial) ou 'memoria' (oficial).",
    )
    parser.add_argument(
        "--saida",
        type=Path,
        default=Path("resultados"),
        help="Diretório onde os arquivos CSV e JSON serão salvos.",
    )
    parser.add_argument(
        "--warmup",
        action="store_true",
        help="Inclui 1 execução de aquecimento marcada (aquecimento=True) antes dos blocos.",
    )
    parser.add_argument(
        "--sem-pausa",
        action="store_true",
        help="Remove a pausa de 1s entre execuções (apenas para testes de validação).",
    )
    parser.add_argument("--validacao", type=Path, help="JSON de validação da memória produzido antes da coleta.")
    parser.add_argument("--ambiente-original", type=Path, help="Metadados da coleta anterior para verificar compatibilidade antes de repetir memória.")
    args = parser.parse_args()
    if tracemalloc.is_tracing():
        parser.error("Desative rastreamento externo de memória antes de executar.")
    if args.modo == "memoria":
        if not args.validacao or not args.ambiente_original or args.warmup or args.sem_pausa:
            parser.error("Memória oficial exige --validacao e --ambiente-original, sem --warmup e sem --sem-pausa.")
        atual = ambiente_atual()
        conferir_validacao(args.validacao, atual)
        anterior = json.loads(args.ambiente_original.read_text(encoding="utf-8"))
        if any(anterior.get(k) != atual.get(k) for k in CHAVES_AMBIENTE):
            parser.error("Ambiente diverge da coleta anterior. Investigue e documente antes de coletar.")

    pasta_saida: Path = args.saida
    if pasta_saida.exists() and any(pasta_saida.iterdir()):
        parser.error("Use um diretório de saída novo ou vazio; dados anteriores não serão sobrescritos.")
    pasta_saida.mkdir(parents=True, exist_ok=True)
    pausa_s = 0.0 if args.sem_pausa else PAUSA_ENTRE_OBSERVACOES_S

    env_info = registrar_ambiente(pasta_saida)
    if args.modo == "validar-memoria":
        validar_instrumentacao(pasta_saida, env_info)
        return
    if args.modo == "memoria":
        shutil.copyfile(args.validacao, pasta_saida / "validacao_memoria.json")
    if env_info["c_long_bits"] == 32:
        print(
            "[AVISO DE PLATAFORMA] C 'long' tem 32 bits neste sistema (Windows). "
            "O acumulador de sum() sairá do fast path em C para PyLong."
        )

    workloads = gerar_workloads([1, 2, 3])
    checksums = verificar_equivalencia_funcional(workloads)

    if args.modo == "piloto":
        precisa_warmup = executar_piloto_aquecimento(workloads, pasta_saida, pausa_s)

        print("\n=== INICIANDO AMOSTRA DO PILOTO (2 repetições - TEMPO) ===")
        cron_tempo = gerar_cronograma(
            SEED_CRONOGRAMA_TEMPO, repeticoes=REPETICOES_PILOTO_BLOCOS, incluir_robustez=True
        )
        executar_sessao_medicao(
            tipo_medicao="tempo",
            cronograma=cron_tempo,
            workloads=workloads,
            checksums=checksums,
            arquivo_csv=pasta_saida / "piloto_tempo_bruto.csv",
            pausa_s=pausa_s,
            incluir_warmup=precisa_warmup,
        )

        print("\n=== INICIANDO AMOSTRA DO PILOTO (2 repetições - MEMÓRIA) ===")
        cron_mem = gerar_cronograma(
            SEED_CRONOGRAMA_MEMORIA, repeticoes=REPETICOES_PILOTO_BLOCOS, incluir_robustez=True
        )
        executar_sessao_medicao(
            tipo_medicao="memoria",
            cronograma=cron_mem,
            workloads=workloads,
            checksums=checksums,
            arquivo_csv=pasta_saida / "piloto_memoria_bruta.csv",
            pausa_s=pausa_s,
            incluir_warmup=precisa_warmup,
        )
        print("\n[Concluído] Arquivos do piloto salvos em:", pasta_saida.resolve())

    elif args.modo == "tempo":
        cron_tempo = gerar_cronograma(
            SEED_CRONOGRAMA_TEMPO, repeticoes=REPETICOES_OFICIAIS, incluir_robustez=True
        )
        with (pasta_saida / "cronograma_tempo.json").open("x", encoding="utf-8") as f:
            json.dump(cron_tempo, f, indent=2, ensure_ascii=False)

        executar_sessao_medicao(
            tipo_medicao="tempo",
            cronograma=cron_tempo,
            workloads=workloads,
            checksums=checksums,
            arquivo_csv=pasta_saida / "tempo_bruto.csv",
            pausa_s=pausa_s,
            incluir_warmup=args.warmup,
        )

    elif args.modo == "memoria":
        cron_mem = gerar_cronograma(
            SEED_CRONOGRAMA_MEMORIA, repeticoes=REPETICOES_OFICIAIS, incluir_robustez=True
        )
        with (pasta_saida / "cronograma_memoria.json").open("x", encoding="utf-8") as f:
            json.dump(cron_mem, f, indent=2, ensure_ascii=False)

        executar_sessao_medicao(
            tipo_medicao="memoria",
            cronograma=cron_mem,
            workloads=workloads,
            checksums=checksums,
            arquivo_csv=pasta_saida / "memoria_bruta.csv",
            pausa_s=pausa_s,
            incluir_warmup=args.warmup,
        )


if __name__ == "__main__":
    main()