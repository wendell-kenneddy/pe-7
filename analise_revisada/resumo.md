# AB2 — Grupo 7 | Resumo da análise

A = list comprehension; B = generator expression. Dados oficiais; nenhuma exclusão.

| Cenário | A (ms) | B (ms) | Δ B−A (ms) | B/A | Variação | Speedup A/B | Pico A (B) | Pico B (B) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| P-N1 | 5,601 | 6,487 | 0,782 | 1,139 | 13,9% | 0,878 | 4001128 | 568 |
| P-N2 | 68,399 | 62,545 | -6,189 | 0,910 | -9,0% | 1,099 | 40448392 | 568 |
| P-N3 | 347,239 | 302,726 | -32,125 | 0,904 | -9,6% | 1,106 | 203945840 | 576 |
| R-C1 | 68,261 | 62,727 | -6,222 | 0,910 | -9,0% | 1,099 | 40448392 | 568 |
| R-C2 | 83,405 | 165,841 | 82,436 | 1,968 | 96,8% | 0,508 | 40448420 | 644 |

Medianas das razões e diferenças calculadas por bloco; não são razões ou diferenças de medianas marginais.

## Hipóteses direcionais

- H1: A: crescimento de pico aproximadamente linear; B: pico menor e crescimento inferior.
- H2: Em C1, a economia de memória pode coexistir com desempenho temporal competitivo; não há previsão de vencedor universal.
- H3: Em C2, recomputação tende a elevar o custo temporal relativo de B, preservando menor pico de memória.

## Referências operacionais pós-piloto

- H1: dentro da referência descritiva.
- H2: dentro da referência descritiva.
- H3: dentro da referência descritiva.

Hipóteses direcionais reformuladas após feedback; referências calibradas ou mantidas após o piloto, não independentes dele. Análise descritiva, sem teste inferencial de equivalência, causalidade ou complexidade assintótica.

## Diagnóstico de ordem

Medianas normalizadas por metade: 0,996 e 1,000. Spearman exploratório: 0,315. Não demonstra ausência de deriva térmica.

## Sensibilidade

- tempo: P-N3 B; mediana 302,72590 → 308,82775 ms sem a primeira observação; variação 2,02%.
- memoria: R-C1 B; mediana 568,00000 → 568,00000 bytes sem a primeira observação; variação 0,00%.

## Auditoria

- 100 observações; 50 blocos nas duas sessões.
- Ordem: 9 de 10 posições divergentes da tabela congelada; JSONs conferem com algoritmo e seeds.
- Tempo: checksum esperado da validação prévia. Memória revisada: resultado validado por chamada, fora da janela de rastreamento.
- A memória é pico incremental rastreado pelo Python, não RSS. A coleta anterior de memória permanece arquivada e não integra os resultados revisados.
- Sensibilidade por célula: consultar sensibilidade_por_celula.csv. Nenhuma exclusão da análise principal.
- Controles ambientais manuais e ausência de interferências não podem ser confirmados pelos arquivos.
- Consultar auditoria.json para ocorrências registradas e rastreabilidade dos arquivos.
