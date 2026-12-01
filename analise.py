#!/usr/bin/env python3
"""AB2 — Atividade 3 | Grupo 7: análise reprodutível da coleta oficial.

Reproduz os cálculos e as quatro visualizações do relatório definitivo de
list comprehension (A) × generator expression (B). Não executa o benchmark,
não altera arquivos de entrada e não descarta observações automaticamente.

Requisitos: Python 3.12+, pandas, numpy, matplotlib.
    python -m pip install pandas numpy matplotlib
    python analise.py --entrada resultados_oficiais --memoria-revisada resultados_memoria_revisada --saida analise_revisada

Por padrão, os caminhos são relativos ao diretório deste script. A saída
contém CSVs (UTF-8, decimal com ponto), JSONs, resumo em Markdown e PNGs.
Uma inconsistência estrutural interrompe a análise com mensagem de erro;
intercorrências registradas são preservadas e sinalizadas para revisão.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import platform
import random
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")  # Funciona também sem interface gráfica (WSL/CI).
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
NIVEIS = {1: 100_000, 2: 1_000_000, 3: 5_000_000}
REPETICOES = 5
SEEDS = {"tempo": 7, "memoria": 8}
COLUNAS = ["run_id", "fase", "tipo_medicao", "bloco", "tratamento", "nivel",
           "n_elementos", "condicao_reuso", "repeticao", "ordem_no_bloco",
           "ordem_global", "aquecimento", "tempo_ns", "pico_mem_bytes",
           "checksum", "seed_dados", "timestamp", "python_version", "observacoes"]
CAMPOS_INCREMENTAIS = ["memoria_base_bytes", "memoria_pico_bytes"]
COLUNAS_REV2 = COLUNAS[:14] + CAMPOS_INCREMENTAIS + COLUNAS[14:]
CHAVES_AMBIENTE = ("sistema_operacional", "os_name", "processador", "arquitetura", "nucleos_logicos",
                  "python_version", "python_implementation", "c_long_bits", "int_info")
CHAVES = ["fase", "nivel", "condicao_reuso"]
GRUPOS = [("principal", 1, "C1"), ("principal", 2, "C1"),
          ("principal", 3, "C1"), ("robustez", 2, "C1"), ("robustez", 2, "C2")]
NOMES = ["P-N1", "P-N2", "P-N3", "R-C1", "R-C2"]
ROTULOS = ["100 mil", "1 milhão", "5 milhões"]
NOME = dict(zip(GRUPOS, NOMES))
MIB = 1024 ** 2
# Primeiros dez blocos transcritos da seção 6.8 do protocolo de 16/11/2026.
# A tabela documental diverge da geração determinística; não é usada para
# alterar o cronograma real nem para excluir dados.
BLOCOS_DOCUMENTADOS = ["P-N1-C1-R4", "P-N2-C1-R4", "R-N2-C1-R3",
                       "P-N3-C1-R1", "P-N3-C1-R2", "P-N3-C1-R4",
                       "P-N1-C1-R5", "R-N2-C2-R5", "P-N2-C1-R1", "P-N3-C1-R3"]


def exigir(condicao: bool, mensagem: str) -> None:
    if not condicao:
        raise ValueError(mensagem)


def cronograma_esperado(seed: int) -> list[dict]:
    """Reconstrói a lógica de gerar_cronograma() de experimento.py."""
    blocos = []
    for fase, nivel, condicao in GRUPOS:
        prefixo = "P" if fase == "principal" else "R"
        for rep in range(1, REPETICOES + 1):
            comeca_ab = (fase, nivel, condicao) in (GRUPOS[0], GRUPOS[2], GRUPOS[3])
            ordem = "AB" if (rep % 2 == 1) == comeca_ab else "BA"
            blocos.append((fase, nivel, condicao, rep, f"{prefixo}-N{nivel}-{condicao}-R{rep}", ordem))
    random.Random(seed).shuffle(blocos)
    registros = []
    for fase, nivel, condicao, rep, bloco, ordem in blocos:
        for pos, tratamento in enumerate(ordem, 1):
            registros.append(dict(fase=fase, bloco=bloco, tratamento=tratamento,
                                  nivel=nivel, n_elementos=NIVEIS[nivel], condicao_reuso=condicao,
                                  repeticao=rep, ordem_no_bloco=pos,
                                  ordem_global=len(registros) + 1, aquecimento=False))
    return registros


def ler_sessao(entrada: Path, tipo: str, revisada: bool = False) -> tuple[pd.DataFrame, list[dict], dict]:
    arquivo = entrada / ("tempo_bruto.csv" if tipo == "tempo" else "memoria_bruta.csv")
    plano = json.loads((entrada / f"cronograma_{tipo}.json").read_text(encoding="utf-8"))
    dados = pd.read_csv(arquivo, dtype={"checksum": "string", "python_version": "string",
                        "observacoes": "string", "aquecimento": "string"}, keep_default_na=False)
    exigir(list(dados.columns) == (COLUNAS_REV2 if revisada else COLUNAS), f"{tipo}: colunas diferentes do protocolo")
    exigir(len(dados) == 50, f"{tipo}: esperadas 50 observações, encontradas {len(dados)}")
    inteiros = ["run_id", "nivel", "n_elementos", "repeticao", "ordem_no_bloco", "ordem_global", "seed_dados"]
    for col in inteiros:
        v = pd.to_numeric(dados[col], errors="raise")
        exigir(v.notna().all() and np.isfinite(v).all() and (v % 1 == 0).all(), f"{tipo}: {col} inválido")
        dados[col] = v.astype("int64")
    exigir(dados.aquecimento.str.lower().eq("false").all(), f"{tipo}: warm-up ou marcação inválida")
    dados["aquecimento"] = False
    exigir(dados.tipo_medicao.eq(tipo).all(), f"{tipo}: tipo de medição incompatível")
    exigir(dados.run_id.tolist() == list(range(1, 51)), f"{tipo}: run_id não sequencial")
    exigir(dados.ordem_global.tolist() == list(range(1, 51)), f"{tipo}: ordem global inválida")
    exigir(dados.seed_dados.eq(42).all(), f"{tipo}: seed de dados divergente")
    exigir(dados.python_version.eq("3.12.10").all(), f"{tipo}: versão de Python divergente da coleta congelada")
    exigir(plano == cronograma_esperado(SEEDS[tipo]), f"{tipo}: JSON diverge do algoritmo/semente do protocolo")
    exigir(dados[list(plano[0])].to_dict("records") == plano, f"{tipo}: CSV diverge do cronograma JSON")
    esperadas = {(*g, t) for g in GRUPOS for t in "AB"}
    contagens = dados.groupby(CHAVES + ["tratamento"]).size()
    exigir(set(contagens.index) == esperadas and contagens.eq(REPETICOES).all(), f"{tipo}: células incompletas")
    exigir(not dados.duplicated(CHAVES + ["tratamento", "repeticao"]).any(), f"{tipo}: repetição duplicada")
    metrica, outra = ("tempo_ns", "pico_mem_bytes") if tipo == "tempo" else ("pico_mem_bytes", "tempo_ns")
    exigir(dados[outra].astype(str).str.strip().eq("").all(), f"{tipo}: métrica da outra sessão preenchida")
    v = pd.to_numeric(dados[metrica], errors="raise")
    exigir(v.notna().all() and np.isfinite(v).all() and (v > 0).all() and (v % 1 == 0).all(), f"{tipo}: métrica inválida")
    dados[metrica] = v.astype("int64")
    if revisada:
        exigir(tipo == "memoria", "Schema revisado destinado à sessão de memória.")
        for col in CAMPOS_INCREMENTAIS:
            x = pd.to_numeric(dados[col], errors="raise")
            exigir(x.notna().all() and np.isfinite(x).all() and (x >= 0).all() and (x % 1 == 0).all(), f"{col}: inválido")
            dados[col] = x.astype("int64")
        exigir((dados.memoria_pico_bytes - dados.memoria_base_bytes).eq(dados.pico_mem_bytes).all(), "Pico incremental não corresponde a pico menos base.")
        exigir(dados.observacoes.str.strip().ne("Divergência funcional na chamada medida").all(), "Falha funcional registrada na memória revisada.")
    exigir(dados.checksum.str.strip().ne("").all(), f"{tipo}: checksum ausente")
    exigir(dados.groupby(["nivel", "condicao_reuso"]).checksum.nunique().eq(1).all(), f"{tipo}: checksums inconsistentes")
    datas = pd.to_datetime(dados.timestamp, errors="raise")
    exigir(datas.notna().all() and datas.is_monotonic_increasing, f"{tipo}: timestamps inválidos")
    gaps = datas.diff().dt.total_seconds().dropna()
    anomalias = dados.loc[dados.observacoes.str.strip().ne(""), ["run_id", "bloco", "tratamento", "observacoes"]].to_dict("records")
    primeiros = dados[dados.ordem_no_bloco == 1].tratamento.value_counts()
    diagnostico = dict(observacoes=len(dados), principal=int(dados.fase.eq("principal").sum()),
                      robustez=int(dados.fase.eq("robustez").sum()), blocos=len(plano)//2,
                      warmups=0, exclusoes=0, seed_ordem=SEEDS[tipo],
                      blocos_AB=int(primeiros.get("A", 0)), blocos_BA=int(primeiros.get("B", 0)),
                      primeiro_timestamp=dados.timestamp.iloc[0], ultimo_timestamp=dados.timestamp.iloc[-1],
                      intervalo_minimo_entre_registros_s=float(gaps.min()),
                      intervalos_menores_que_1s=int((gaps < 1).sum()),
                      ocorrencias_registradas=anomalias, cronograma_confere=True,
                      checksums_registrados_consistentes=True)
    if revisada:
        diagnostico.update(base_min_bytes=int(dados.memoria_base_bytes.min()), base_max_bytes=int(dados.memoria_base_bytes.max()), pico_incremental_validado=True, checksum_por_chamada=True)
    return dados, plano, diagnostico


def pivotar(dados: pd.DataFrame, g: tuple, metrica: str) -> pd.DataFrame:
    # Pareamento por bloco (não pela ordem global nem pela posição no CSV).
    d = dados.groupby(CHAVES).get_group(g)
    p = d.pivot(index=["repeticao", "bloco"], columns="tratamento", values=metrica).sort_index()
    exigir(len(p) == REPETICOES and p.notna().all().all(), f"{g}: pareamento incompleto")
    return p


def estatisticas(v: pd.Series) -> dict:
    q1, q3 = v.quantile([.25, .75], interpolation="linear")
    med = v.median()
    return dict(repeticoes=len(v), mediana=med, media=v.mean(), dp_amostral=v.std(ddof=1),
                q1=q1, q3=q3, iqr=q3-q1, minimo=v.min(), maximo=v.max(),
                amplitude=v.max()-v.min(), iqr_relativo_pct=100*(q3-q1)/med)


def gerar_tabelas(tempo: pd.DataFrame, memoria: pd.DataFrame):
    tempo = tempo.copy()
    tempo["ms"] = tempo.tempo_ns / 1e6
    tempo["tempo_normalizado"] = tempo.ms / tempo.groupby(CHAVES + ["tratamento"]).ms.transform("median")
    P = [pivotar(tempo, g, "ms") for g in GRUPOS]
    Q = [pivotar(memoria, g, "pico_mem_bytes") for g in GRUPOS]
    descritivas, pares, comparacoes, ordens = [], [], [], []
    for g, p, q in zip(GRUPOS, P, Q):
        fase, nivel, condicao = g
        base = dict(cenario=NOME[g], fase=fase, nivel=nivel, n_elementos=NIVEIS[nivel], condicao_reuso=condicao)
        for t in "AB":
            for nome, v, unidade in [("tempo", p[t], "ms"), ("memoria", q[t], "bytes")]:
                linha = dict(**base, tratamento=t, metrica=nome, unidade=unidade, **estatisticas(v))
                if nome == "tempo":
                    linha["throughput_mediano_elementos_s"] = (NIVEIS[nivel] / (v/1000)).median()
                else:
                    linha["pico_mediano_MiB"] = v.median()/MIB
                descritivas.append(linha)
        r = p.B/p.A
        s = p.A/p.B
        delta = p.B-p.A
        mr = q.A/q.B
        mp = 100*q.B/q.A
        # As duas sessões são independentes: não calcular correlação tempo/memória
        # por repetição. Os pares abaixo são A/B *dentro* de cada sessão.
        for (rep, bloco), a in p.iterrows():
            b = q.loc[(rep, bloco)]
            for tipo, x, dados in [("tempo", a, tempo), ("memoria", b, memoria)]:
                registro = dados[dados.bloco.eq(bloco)].set_index("tratamento")
                linha = dict(**base, tipo_medicao=tipo, repeticao=rep, bloco=bloco,
                             ordem_interna="AB" if registro.loc["A", "ordem_no_bloco"] == 1 else "BA",
                             ordem_global_A=int(registro.loc["A", "ordem_global"]),
                             ordem_global_B=int(registro.loc["B", "ordem_global"]))
                if tipo == "tempo":
                    linha.update(tempo_A_ms=x.A, tempo_B_ms=x.B, delta_B_menos_A_ms=x.B-x.A,
                                 razao_tempo_B_A=x.B/x.A, speedup_A_B=x.A/x.B,
                                 variacao_tempo_pct=100*(x.B/x.A-1))
                else:
                    linha.update(pico_A_bytes=int(x.A), pico_B_bytes=int(x.B),
                                 razao_pico_A_B=x.A/x.B, pico_B_pct_A=100*x.B/x.A,
                                 reducao_memoria_pct=100*(1-x.B/x.A))
                pares.append(linha)
        comparacoes.append(dict(**base, pares_tempo=len(r), pares_memoria=len(mr),
                                tempo_A_mediana_ms=p.A.median(), tempo_B_mediana_ms=p.B.median(),
                                delta_mediana_B_menos_A_ms=delta.median(),
                                razao_tempo_B_A_mediana=r.median(), razao_tempo_B_A_min=r.min(),
                                razao_tempo_B_A_max=r.max(), variacao_tempo_pct=100*(r.median()-1),
                                speedup_A_B_mediana=s.median(), pico_A_mediana_bytes=q.A.median(),
                                pico_B_mediana_bytes=q.B.median(), razao_pico_A_B_mediana=mr.median(),
                                pico_B_pct_A_mediana=mp.median(), reducao_memoria_pct_mediana=100-mp.median(),
                                pares_A_mais_rapido=int((delta>0).sum()), pares_B_mais_rapido=int((delta<0).sum()),
                                empates=int((delta==0).sum())))
        primeiros = tempo[(tempo.bloco.isin(p.index.get_level_values("bloco"))) & tempo.ordem_no_bloco.eq(1)]
        for t in "AB":
            ids = primeiros.loc[primeiros.tratamento.eq(t), "bloco"]
            v = r[r.index.get_level_values("bloco").isin(ids)]
            ordens.append(dict(**base, ordem_interna="AB" if t == "A" else "BA", pares=len(v),
                               razao_B_A_mediana=v.median(), minimo=v.min(), maximo=v.max()))
    return tempo, P, Q, pd.DataFrame(descritivas), pd.DataFrame(pares), pd.DataFrame(comparacoes), pd.DataFrame(ordens)


def sensibilidade(dados: pd.DataFrame, tipo: str) -> dict:
    metrica = "ms" if tipo == "tempo" else "pico_mem_bytes"
    primeira = dados.iloc[0]
    g = tuple(primeira[k] for k in CHAVES)
    celula = dados.groupby(CHAVES + ["tratamento"]).get_group((*g, primeira.tratamento))
    com = celula[metrica].median()
    sem = celula.loc[celula.run_id.ne(primeira.run_id), metrica].median()
    p = pivotar(dados, g, metrica)
    r = p.B/p.A if tipo == "tempo" else p.A/p.B
    sem_bloco = r[r.index.get_level_values("bloco") != primeira.bloco]
    return dict(tipo_medicao=tipo, cenario=NOME[g], tratamento=primeira.tratamento,
                bloco=primeira.bloco, unidade="ms" if tipo == "tempo" else "bytes",
                primeira_observacao=float(primeira[metrica]), mediana_com=float(com), mediana_sem=float(sem),
                variacao_pct=float(100*(sem/com-1)), definicao_razao="B/A" if tipo == "tempo" else "A/B",
                razao_mediana_com_todos_blocos=float(r.median()), razao_mediana_sem_primeiro_bloco=float(sem_bloco.median()),
                nota="Análise complementar; nenhuma observação excluída da análise principal.")


def sensibilidade_por_celula(dados: pd.DataFrame, tipo: str) -> list[dict]:
    """Exploratória: primeira observação cronológica por célula e primeiro par por cenário."""
    metrica = "ms" if tipo == "tempo" else "pico_mem_bytes"
    registros = []
    for g in GRUPOS:
        grupo = dados.groupby(CHAVES).get_group(g).sort_values("ordem_global")
        primeiro_bloco = grupo.iloc[0].bloco
        p = pivotar(dados, g, metrica)
        razao = p.B/p.A if tipo == "tempo" else p.A/p.B
        restantes = razao[razao.index.get_level_values("bloco") != primeiro_bloco]
        for t in "AB":
            celula = grupo[grupo.tratamento.eq(t)]
            primeira = celula.iloc[0]
            med = celula[metrica].median()
            sem = celula.iloc[1:][metrica].median()
            registros.append(dict(tipo_medicao=tipo, cenario=NOME[g], tratamento=t,
                unidade="ms" if tipo == "tempo" else "bytes", primeira_ordem_global=int(primeira.ordem_global),
                primeiro_bloco=primeiro_bloco, primeira_observacao=float(primeira[metrica]),
                mediana_com=float(med), mediana_sem=float(sem), variacao_mediana_pct=float(100*(sem/med-1)),
                razao_definicao="B/A" if tipo == "tempo" else "A/B", razao_mediana_com=float(razao.median()),
                razao_mediana_sem_primeiro_bloco=float(restantes.median())))
    return registros


def hipoteses(P: list, Q: list) -> dict:
    r = [p.B/p.A for p in P]
    crescimento = Q[2].A.median()/Q[0].A.median()
    b = pd.concat([q.B for q in Q[:3]])
    frac = Q[4].B/Q[4].A
    h2 = [float(v.median()) for v in r[:3]]
    ma = [float(q.A.median()) for q in Q[:3]]
    mb = [float(q.B.median()) for q in Q[:3]]
    h3 = float(r[4].median())
    return {
        "hipoteses_direcionais": {
            "H1": dict(previsao="A: crescimento de pico aproximadamente linear; B: pico menor e crescimento inferior.",
                       pico_A_por_elemento_bytes=dict(zip(NOMES[:3], [v/NIVEIS[i] for i,v in enumerate(ma,1)])),
                       picos_A_medianos_bytes=dict(zip(NOMES[:3], ma)), picos_B_medianos_bytes=dict(zip(NOMES[:3], mb)),
                       B_menor_em_todos_os_niveis=all(x<y for x,y in zip(mb,ma)),
                       crescimento_A_N3_N1=float(crescimento), crescimento_B_N3_N1=mb[2]/mb[0]),
            "H2": dict(previsao="Em C1, a economia de memória pode coexistir com desempenho temporal competitivo; não há previsão de vencedor universal.",
                       razoes_B_A=dict(zip(NOMES[:3],h2)), variacao_pct=dict(zip(NOMES[:3],[100*(v-1) for v in h2])),
                       nota="Interpretar magnitudes e dispersão; competitividade é descritiva, não teste de equivalência."),
            "H3": dict(previsao="Em C2, recomputação tende a elevar o custo temporal relativo de B, preservando menor pico de memória.",
                       razao_C1=float(r[3].median()), razao_C2=h3,
                       direcao_observada=bool(h3>1 and h3>r[3].median() and Q[4].B.median()<Q[4].A.median()))},
        "referencias_operacionais_pos_piloto": {
            "H1": dict(crescimento_A_N3_N1=float(crescimento), pico_B_min_bytes=int(b.min()),
                       pico_B_max_bytes=int(b.max()), faixa_A=[40,60], limite_B_bytes=1_000_000,
                       dentro_da_referencia=bool(40<=crescimento<=60 and b.max()<1_000_000)),
            "H2": dict(razoes_medianas_B_A=dict(zip(NOMES[:3],h2)), faixa=[.70,1.30],
                       todos_pares_na_faixa=bool(all(v.between(.70,1.30).all() for v in r[:3])),
                       dentro_da_referencia=all(.70<=v<=1.30 for v in h2)),
            "H3": dict(razao_mediana_B_A_C2=h3, limiar=1.5, pico_B_pct_A_mediana=float(100*frac.median()),
                       dentro_da_referencia=bool(h3>=1.5 and frac.median()<.01))},
        "nota": "Hipóteses direcionais reformuladas após feedback; referências calibradas ou mantidas após o piloto, não independentes dele. Análise descritiva, sem teste inferencial de equivalência, causalidade ou complexidade assintótica."
    }


# Visualizações equivalentes às do relatório. As escalas e os pontos são
# calculados a partir dos dados; nenhuma coordenada de medição é fixa.
AZUL, LARANJA, INK, MUTED, GRID = "#24578A", "#B85529", "#172B40", "#526476", "#DCE4EB"
ESTILO = {"font.family": "DejaVu Sans", "font.size": 9, "axes.titlesize": 10,
          "axes.labelsize": 9, "axes.spines.top": False, "axes.spines.right": False,
          "axes.edgecolor": "#9AA9B7", "axes.labelcolor": INK, "xtick.color": INK,
          "ytick.color": INK, "text.color": INK, "legend.fontsize": 8,
          "figure.facecolor": "white", "savefig.facecolor": "white"}


def configurar_eixo(ax):
    ax.grid(axis="y", alpha=.45, color=GRID)
    ax.set_axisbelow(True)


def salvar_grafico(fig, pasta: Path, nome: str):
    fig.savefig(pasta / f"{nome}.png", dpi=220, bbox_inches="tight", pad_inches=.12)
    plt.close(fig)


def series_pareadas(ax, arrays, rotulos, ylabel, log=False, pontos=False):
    for t, cor, marcador, offset in [("A", AZUL, "o", -.055), ("B", LARANJA, "s", .055)]:
        x = np.arange(len(arrays)) + offset
        y = [a[t].median() for a in arrays]
        ax.plot(x, y, marker=marcador, color=cor, lw=1.7, label=f"{t} — " + ("lista" if t == "A" else "gerador"))
        if pontos:
            for pos, a in zip(x, arrays):
                ax.scatter(pos + np.linspace(-.022, .022, len(a)), a[t], s=16, color=cor, alpha=.65, zorder=3)
        else:
            ax.errorbar(x, y, yerr=[[v-a[t].min() for v,a in zip(y, arrays)],
                                  [a[t].max()-v for v,a in zip(y, arrays)]],
                        fmt="none", color=cor, capsize=3, lw=1)
    ax.set_xticks(np.arange(len(arrays)), rotulos)
    ax.set_ylabel(ylabel)
    configurar_eixo(ax)
    if log:
        ax.set_yscale("log")
    ax.legend(loc="best", frameon=False)


def gerar_graficos(tempo, P, Q, pasta):
    pasta.mkdir(parents=True, exist_ok=True)
    with plt.rc_context(ESTILO):
        fig, ax = plt.subplots(1, 2, figsize=(8.3, 2.65), layout="constrained")
        series_pareadas(ax[0], P[:3], ROTULOS, "Tempo (ms, escala log)", True)
        series_pareadas(ax[1], [q/MIB for q in Q[:3]], ROTULOS, "Pico incremental rastreado (MiB, log)", True)
        ax[0].set_title("a) Tempo mediano e mínimo–máximo")
        ax[1].set_title("b) Pico mediano de memória")
        for a in ax:
            a.set_xlabel("Quantidade de elementos (n)")
        salvar_grafico(fig, pasta, "g1_comparacao_principal")

        fig, axs = plt.subplots(1, 3, figsize=(8.25, 2.25), layout="constrained")
        for i, ax in enumerate(axs):
            for t, cor, marcador, x in [("A", AZUL, "o", 0), ("B", LARANJA, "s", 1)]:
                v = P[i][t]
                ax.scatter(x + np.linspace(-.08, .08, len(v)), v, color=cor, marker=marcador, s=29, alpha=.85)
                ax.hlines(v.median(), x-.21, x+.21, color=cor, lw=2.1)
            ax.set_title(f"N{i+1} — {ROTULOS[i]}")
            ax.set_xticks([0, 1], ["A", "B"])
            ax.set(xlim=(-.45, 1.45), ylabel="Tempo (ms)", xlabel="Tratamento")
            configurar_eixo(ax)
        salvar_grafico(fig, pasta, "g2_variabilidade")

        fig, ax = plt.subplots(1, 2, figsize=(8.25, 2.8), layout="constrained")
        series_pareadas(ax[0], P[3:], ["C1: sum", "C2: sum, max, min"], "Tempo (ms)", pontos=True)
        series_pareadas(ax[1], [q/MIB for q in Q[3:]], ["C1: sum", "C2: sum, max, min"],
                        "Pico incremental rastreado (MiB, log)", log=True, pontos=True)
        ax[0].set_title("a) Tempo e repetições")
        ax[1].set_title("b) Memória e repetições")
        for a in ax:
            a.set_xlabel("Padrão de consumo (n = 1 milhão)")
        salvar_grafico(fig, pasta, "g3_robustez")

        fig, ax = plt.subplots(figsize=(8.25, 2.25), layout="constrained")
        for t, cor, marcador in [("A", AZUL, "o"), ("B", LARANJA, "s")]:
            d = tempo[tempo.tratamento.eq(t)]
            ax.scatter(d.ordem_global, d.tempo_normalizado, s=22, color=cor, marker=marcador, label=t)
        ax.axhline(1, color=MUTED, ls="--", lw=1)
        ax.set(xlabel="Ordem global da sessão de tempo", ylabel="Tempo / mediana da célula", xlim=(0,51))
        configurar_eixo(ax)
        ax.legend(frameon=False, ncols=2)
        salvar_grafico(fig, pasta, "g4_diagnostico_ordem")


def escrever_json(caminho: Path, obj: dict) -> None:
    caminho.write_text(json.dumps(obj, indent=2, ensure_ascii=False, allow_nan=False)+"\n", encoding="utf-8")


def escrever_csv(caminho: Path, dados: pd.DataFrame) -> None:
    dados.to_csv(caminho, index=False, encoding="utf-8", float_format="%.15g")


def resumo_markdown(comp, h, ordem, sens, auditoria):
    def fmt(v, n=3):
        return "indefinido" if v is None else f"{v:.{n}f}".replace(".", ",")
    linhas = ["# AB2 — Grupo 7 | Resumo da análise", "",
              "A = list comprehension; B = generator expression. Dados oficiais; nenhuma exclusão.", "",
              "| Cenário | A (ms) | B (ms) | Δ B−A (ms) | B/A | Variação | Speedup A/B | Pico A (B) | Pico B (B) |",
              "|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for r in comp.itertuples():
        linhas.append(f"| {r.cenario} | {fmt(r.tempo_A_mediana_ms)} | {fmt(r.tempo_B_mediana_ms)} | "
                      f"{fmt(r.delta_mediana_B_menos_A_ms)} | {fmt(r.razao_tempo_B_A_mediana)} | "
                      f"{fmt(r.variacao_tempo_pct,1)}% | {fmt(r.speedup_A_B_mediana)} | "
                      f"{r.pico_A_mediana_bytes:.0f} | {r.pico_B_mediana_bytes:.0f} |")
    linhas += ["", "Medianas das razões e diferenças calculadas por bloco; não são razões ou diferenças de medianas marginais.",
               "", "## Hipóteses direcionais", ""]
    for nome, item in h["hipoteses_direcionais"].items():
        linhas.append(f"- {nome}: {item['previsao']}")
    linhas += ["", "## Referências operacionais pós-piloto", ""]
    for nome, item in h["referencias_operacionais_pos_piloto"].items():
        linhas.append(f"- {nome}: {'dentro' if item['dentro_da_referencia'] else 'fora'} da referência descritiva.")
    linhas += ["", h["nota"], "", "## Diagnóstico de ordem", "",
               f"Medianas normalizadas por metade: {fmt(ordem['mediana_normalizada_primeira_metade'])} e {fmt(ordem['mediana_normalizada_segunda_metade'])}. "
               f"Spearman exploratório: {fmt(ordem['spearman_ordem_tempo_normalizado'])}. Não demonstra ausência de deriva térmica.",
               "", "## Sensibilidade", ""]
    for tipo, s in sens.items():
        linhas.append(f"- {tipo}: {s['cenario']} {s['tratamento']}; mediana {fmt(s['mediana_com'],5)} → "
                      f"{fmt(s['mediana_sem'],5)} {s['unidade']} sem a primeira observação; variação {fmt(s['variacao_pct'],2)}%.")
    linhas += ["", "## Auditoria", "",
               f"- {auditoria['total_observacoes']} observações; {auditoria['total_blocos']} blocos nas duas sessões.",
               f"- Ordem: {auditoria['divergencia_ordem_documental']['posicoes_divergentes']} de 10 posições divergentes da tabela congelada; JSONs conferem com algoritmo e seeds.",
               "- Tempo: checksum esperado da validação prévia. Memória revisada: resultado validado por chamada, fora da janela de rastreamento.",
               "- A memória é pico incremental rastreado pelo Python, não RSS. A coleta anterior de memória permanece arquivada e não integra os resultados revisados.",
               "- Sensibilidade por célula: consultar sensibilidade_por_celula.csv. Nenhuma exclusão da análise principal.",
               "- Controles ambientais manuais e ausência de interferências não podem ser confirmados pelos arquivos.",
               "- Consultar auditoria.json para ocorrências registradas e rastreabilidade dos arquivos.", ""]
    return "\n".join(linhas)


def executar(entrada: Path, memoria_revisada: Path, saida: Path) -> None:
    entrada, memoria_revisada, saida = entrada.resolve(), memoria_revisada.resolve(), saida.resolve()
    exigir(len({entrada, memoria_revisada, saida}) == 3, "Use diretórios distintos para coleta anterior, nova memória e análise.")
    exigir(not saida.exists() or not any(saida.iterdir()), "Use um diretório de saída novo ou vazio.")
    arquivos = {f"anterior/{nome}": entrada/nome for nome in
                ("tempo_bruto.csv", "memoria_bruta.csv", "cronograma_tempo.json", "cronograma_memoria.json", "ambiente.json")}
    arquivos.update({f"memoria_revisada/{nome}": memoria_revisada/nome for nome in
                    ("memoria_bruta.csv", "cronograma_memoria.json", "ambiente.json", "validacao_memoria.json")})
    for nome, caminho in arquivos.items():
        exigir(caminho.is_file(), f"Arquivo de entrada ausente: {caminho}")
    hashes = {nome: hashlib.sha256(caminho.read_bytes()).hexdigest() for nome,caminho in arquivos.items()}
    T, ct, at = ler_sessao(entrada, "tempo")
    M0, _, am0 = ler_sessao(entrada, "memoria")
    M, _, am = ler_sessao(memoria_revisada, "memoria", revisada=True)
    exigir(T.groupby(["nivel", "condicao_reuso"]).checksum.first().equals(
           M.groupby(["nivel", "condicao_reuso"]).checksum.first()), "Checksums divergentes entre sessões")
    ambiente = json.loads((entrada/"ambiente.json").read_text(encoding="utf-8"))
    ambiente_memoria = json.loads((memoria_revisada/"ambiente.json").read_text(encoding="utf-8"))
    validacao = json.loads((memoria_revisada/"validacao_memoria.json").read_text(encoding="utf-8"))
    exigir(all(ambiente.get(k)==ambiente_memoria.get(k) for k in CHAVES_AMBIENTE), "Ambiente revisado diverge dos metadados da coleta original; documente e avalie antes de combinar.")
    exigir(validacao.get("status")=="aprovado" and validacao.get("revisao")==ambiente_memoria.get("revisao_memoria")=="2-incremental", "Validação da instrumentação ausente ou inválida")
    exigir(validacao.get("sha256_experimento")==ambiente_memoria.get("sha256_experimento") and bool(validacao.get("sha256_experimento")), "Código da coleta diverge da validação")
    exigir(all(validacao["ambiente"].get(k)==ambiente_memoria.get(k) for k in CHAVES_AMBIENTE), "Ambiente da validação diverge da nova coleta")
    exigir(pd.Timestamp(validacao["ambiente"]["timestamp_coleta"])<=pd.Timestamp(ambiente_memoria["timestamp_coleta"])<=pd.Timestamp(am["primeiro_timestamp"]), "Validação deve anteceder a coleta")
    controles=validacao["registros"]
    nomes={"sem_operacao","alocacao_conhecida_64KiB","A-C1","B-C1","A-C2","B-C2"}
    exigir(len(controles)==18 and {(c["controle"],c["repeticao"]) for c in controles}=={(n,r) for n in nomes for r in range(1,4)}, "Controles técnicos incompletos")
    exigir(all(c["memoria_pico_bytes"]-c["memoria_base_bytes"]==c["pico_mem_bytes"]>=0 and c["memoria_base_bytes"]>=0 for c in controles), "Aritmética inválida nos controles")
    exigir(all(c["pico_mem_bytes"]>=65536 for c in controles if c["controle"]=="alocacao_conhecida_64KiB"), "Controle de alocação conhecida falhou")
    T, P, Q, desc, pares, comp, ordens = gerar_tabelas(T, M)
    norm = T.tempo_normalizado
    # Pearson dos postos equivale a Spearman e dispensa scipy.
    ordem = dict(mediana_normalizada_primeira_metade=float(norm[T.ordem_global<=25].median()),
                 mediana_normalizada_segunda_metade=float(norm[T.ordem_global>25].median()),
                 spearman_ordem_tempo_normalizado=float(T.ordem_global.rank().corr(norm.rank()))
                 if norm.nunique() > 1 else None,
                 nota="Diagnóstico exploratório; não mede temperatura ou frequência de CPU.")
    sens = {"tempo": sensibilidade(T, "tempo"), "memoria": sensibilidade(M, "memoria")}
    sens_celulas = sensibilidade_por_celula(T, "tempo") + sensibilidade_por_celula(M, "memoria")
    h = hipoteses(P, Q)
    primeiros = [p["bloco"] for p in ct if p["ordem_no_bloco"] == 1][:10]
    divergencia = dict(documentados=BLOCOS_DOCUMENTADOS, executados=primeiros,
                      posicoes_divergentes=sum(a!=b for a,b in zip(BLOCOS_DOCUMENTADOS, primeiros)),
                      nota="Causa e data não documentadas; não implica mudança durante a coleta.")
    auditoria = dict(total_observacoes=len(T)+len(M), total_blocos=at["blocos"]+am["blocos"],
                    total_exclusoes=0, sessoes={"tempo":at,"memoria":am}, ambiente_registrado=ambiente, ambiente_memoria_revisada=ambiente_memoria,
                    validacao_memoria=validacao, memoria_anterior_preservada=am0,
                    nota_coleta="50 tempos originais + 50 novas memórias. A memória anterior não integra a análise principal.",
                    divergencia_ordem_documental=divergencia, sha256_entradas=hashes,
                    ambiente_analise=dict(python=platform.python_version(), pandas=pd.__version__,
                                         numpy=np.__version__, matplotlib=matplotlib.__version__),
                    nota_checksum="Tempo original: checksum esperado. Memória revisada: código registra o resultado de cada chamada e verifica sua equivalência após encerrar o rastreamento.")
    # Calcular e validar antes de gravar qualquer resultado. Nunca sobrescrever
    # arquivos brutos. Para regenerar, use um novo diretório de saída.
    saida.mkdir(parents=True, exist_ok=True)
    for nome, tabela in [("estatisticas_descritivas.csv",desc), ("comparacoes_pareadas.csv",comp),
                         ("pares_individuais.csv",pares), ("efeito_ordem.csv",ordens),
                         ("sensibilidade_por_celula.csv",pd.DataFrame(sens_celulas)),
                         ("auditoria_memoria_incremental.csv",M[["run_id","bloco","tratamento","memoria_base_bytes","memoria_pico_bytes","pico_mem_bytes"]]),
                         ("tempo_normalizado.csv",T[["run_id", "bloco", *CHAVES, "tratamento", "ordem_global", "ms", "tempo_normalizado"]])]:
        escrever_csv(saida/nome, tabela)
    for nome, obj in [("auditoria.json",auditoria), ("diagnostico_ordem.json",ordem),
                      ("sensibilidade.json",sens), ("hipoteses.json",h)]:
        escrever_json(saida/nome, obj)
    gerar_graficos(T, P, Q, saida/"graficos")
    (saida/"resumo.md").write_text(resumo_markdown(comp,h,ordem,sens,auditoria), encoding="utf-8")
    exigir(all(hashlib.sha256(arquivos[n].read_bytes()).hexdigest()==v for n,v in hashes.items()), "Arquivos de entrada mudaram durante a análise")
    print(f"Análise concluída: {auditoria['total_observacoes']} observações, {auditoria['total_blocos']} blocos, 0 exclusões.")
    print(comp[["cenario","tempo_A_mediana_ms","tempo_B_mediana_ms","razao_tempo_B_A_mediana","speedup_A_B_mediana"]].to_string(index=False))
    print(f"Resultados: {saida}")
    if at["ocorrencias_registradas"] or am["ocorrencias_registradas"]:
        print("ATENÇÃO: ocorrências registradas foram preservadas; consultar auditoria.json.", file=sys.stderr)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--entrada", type=Path, default=ROOT/"resultados_oficiais", help="Diretório dos CSVs e JSONs oficiais")
    parser.add_argument("--memoria-revisada", type=Path, default=ROOT/"resultados_memoria_revisada", help="Diretório da nova sessão de memória auditada")
    parser.add_argument("--saida", type=Path, default=ROOT/"analise_revisada", help="Diretório de resultados processados")
    args = parser.parse_args()
    try:
        executar(args.entrada, args.memoria_revisada, args.saida)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f"Erro na análise: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
