# Por que comprimir no máximo é um erro em tempo real: Brotli vs. Gzip na prática

Quem mantém serviços de streaming em tempo real via WebSockets conhece bem o problema: payloads JSON altamente repetitivos (snapshots de *order book*, atualizações de estado, lotes de eventos) inflam rapidamente o tráfego de saída (*egress*). Uma estrutura simples com centenas de registros repetindo chaves como `"price"`, `"quantity"`, `"orders"` e `"updated_at"` facilmente ocupa dezenas de kilobytes por mensagem.

Quando a conta de banda começa a incomodar, a reação instintiva costuma ser habilitar compressão e seguir um mito antigo: **"se dá para comprimir mais, é só colocar no nível máximo (`gzip -9` ou `brotli -11`)"**.

Em arquivos estáticos (JS/CSS servidos via CDN), esse raciocínio faz sentido porque você comprime uma vez e serve milhões de vezes. Em streaming em tempo real, você comprime **a cada mensagem**, dentro do caminho crítico de latência e disputando CPU com serialização, rede e o próprio *event loop* de escrita dos sockets.

Para trocar achismo por dados, escrevi um benchmark reproduzível em Go comparando `compress/gzip` (stdlib) e `github.com/andybalholm/brotli` em dois cenários típicos: um evento curto (`small`) e um snapshot estruturado (`large`).

---

## O ambiente de execução

Todos os números deste artigo saíram diretamente da execução local registrada em [`results/terminal_output.txt`](../results/terminal_output.txt):

| Item | Valor |
| --- | --- |
| **SO** | Fedora Linux 44 (Workstation Edition) — kernel `7.3.8-200.fc44.x86_64` |
| **Arquitetura** | `amd64` |
| **CPU** | `Intel(R) Xeon(R) CPU E3-1240 v5 @ 3.50GHz` (8 logical CPUs) |
| **Memória** | `15.5 GiB` |
| **Go** | `go1.26.11-X:nodwarf5` (`GOMAXPROCS=1`) |
| **Brotli** | `github.com/andybalholm/brotli v1.3.0` |
| **Timestamp (UTC)** | `2026-12-28T22:58:22Z` |

---

## Metodologia

Para evitar ruído de alocação de memória e *garbage collection*, o loop de medição segue práticas próximas de produção:

1. **Payloads sintéticos e determinísticos** (seed fixa `PCG(42, 1337)`):
   - `small` (`201 bytes`): evento único de tick (`type`, `channel`, `symbol`, `price`, `quantity`, `side`, `sequence`, `timestamp`, `trade_id`).
   - `large` (`28509 bytes`): snapshot de *order book* com 160 `bids` e 160 `asks`, cada item com `price`, `quantity`, `orders` e `updated_at`.
2. **Reuso de buffers e writers**: um único `bytes.Buffer` e instâncias reutilizadas via `Reset(&buf)` em todas as iterações.
3. **Verificação *lossless* e *warm-up***: antes de cronometrar, o benchmark descomprime o primeiro resultado para validar integridade e executa *warm-up* (`50` iterações nos níveis rápidos e `5` no `brotli-11`).
4. **Isolamento em 1 core**: `runtime.GOMAXPROCS(1)` para medir o throughput real por núcleo.
5. **Amostragem adaptativa (`N`)**: níveis muito lentos usam um `N` menor para manter o tempo total viável sem perder estabilidade, e o valor exato de `N` aparece em todas as tabelas.
6. **Cenário ilustrativo de *egress* mensal** (GB decimal = 10⁹ bytes):

```text
compressed_bytes * 30,000 msg/cycle * 1 cycle/s * 2,592,000 s/month / 1,000,000,000
```

Ou seja, 30.000 mensagens por ciclo, a 1 ciclo por segundo, durante 30 dias (`77.760.000.000` mensagens/mês). Aplicar essa taxa diretamente a snapshots `large` gera um teto ilustrativo (~2,2 PB/mês sem compressão); em tráfego real, a maior parte das 30.000 msg/s costuma ser de ticks/deltas pequenos e apenas uma fração corresponde a snapshots completos.

---

## Resultados reais

| Payload | Algoritmo | N | Orig (B) | Comp (B) | Redução (%) | p50 (µs) | p95 (µs) | p99 (µs) | msg/s (1 core) | Egress (GB/mês) |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `small` | `none` | 50000 | 201 | 201 | 0.00 | 0.06 | 0.06 | 0.08 | 9781345.8 | 15629.76 |
| `small` | `gzip-1` | 5000 | 201 | 181 | 9.95 | 8.06 | 18.67 | 29.95 | 95613.2 | 14074.56 |
| `small` | `gzip-4` | 5000 | 201 | 180 | 10.45 | 21.93 | 39.33 | 61.91 | 38476.1 | 13996.80 |
| `small` | `gzip-9` | 5000 | 201 | 180 | 10.45 | 21.96 | 37.05 | 52.71 | 41753.1 | 13996.80 |
| `small` | `brotli-1` | 5000 | 201 | 181 | 9.95 | 7.44 | 10.09 | 22.48 | 123622.4 | 14074.56 |
| `small` | `brotli-4` | 5000 | 201 | 147 | 26.87 | 22.62 | 41.54 | 58.54 | 39304.4 | 11430.72 |
| `small` | `brotli-6` | 2000 | 201 | 143 | 28.86 | 22.12 | 36.86 | 52.71 | 41840.4 | 11119.68 |
| `small` | `brotli-11` | 200 | 201 | 135 | 32.84 | 1128.81 | 1361.28 | 1592.79 | 862.7 | 10497.60 |
| `large` | `none` | 20000 | 28509 | 28509 | 0.00 | 0.64 | 0.70 | 0.89 | 1349446.5 | 2216859.84 |
| `large` | `gzip-1` | 1000 | 28509 | 3158 | 88.92 | 85.65 | 127.98 | 163.63 | 10762.4 | 245566.08 |
| `large` | `gzip-4` | 1000 | 28509 | 2921 | 89.75 | 165.71 | 215.32 | 278.42 | 5771.1 | 227136.96 |
| `large` | `gzip-9` | 1000 | 28509 | 2527 | 91.14 | 1125.00 | 1361.87 | 1470.52 | 855.6 | 196499.52 |
| `large` | `brotli-1` | 1000 | 28509 | 3227 | 88.68 | 86.21 | 175.89 | 197.48 | 9160.7 | 250931.52 |
| `large` | `brotli-4` | 500 | 28509 | 2646 | 90.72 | 356.80 | 607.90 | 628.63 | 2601.3 | 205752.96 |
| `large` | `brotli-6` | 250 | 28509 | 2390 | 91.62 | 565.99 | 900.50 | 1045.71 | 1622.7 | 185846.40 |
| `large` | `brotli-11` | 30 | 28509 | 2032 | 92.87 | 64757.29 | 66408.78 | 66690.82 | 15.4 | 158008.32 |

### Redução de tamanho vs. latência p95 (payload `large`)

![Payload Reduction vs. p95 Latency — Large JSON](../results/size_vs_latency_large.png)

### Payloads pequenos vs. grandes

![Compression Ratio: Small Tick vs. Large Snapshot](../results/size_comparison_small_vs_large.png)

### Throughput por algoritmo (1 core)

![Single-Core Compression Throughput](../results/throughput_comparison.png)

---

## Onde está o *sweet spot* (e por que o nível máximo quebra o sistema)

A curva de retornos decrescentes no payload `large` (`28509 bytes`) é brutal:

- Só de sair de `none` para **`gzip-1`**, o payload cai de `28509` para `3158` bytes (**`88.92%`** de redução). No cenário ilustrativo de 30.000 msg/s, o egress despenca de `2216859.84` GB/mês para `245566.08` GB/mês — uma economia de `1971293.76` GB/mês — gastando apenas `127.98 µs` no p95 e mantendo `10762.4` msg/s em 1 único core.
- Subir para **`gzip-4`** reduz mais `237` bytes (`+0.83` pp), mas a latência p95 sobe `1.68×` (`215.32 µs`) e o throughput cai quase pela metade (`5771.1` msg/s).
- Subir para **`gzip-9`** economiza `631` bytes além do `gzip-1` (`+2.22` pp), mas a latência p95 explode **`10.64×`** (`1361.87 µs`) e o throughput despenca `12.58×` (`855.6` msg/s).
- **`brotli-6`** alcança `91.62%` (`2390` bytes, `+2.70` pp sobre `gzip-1`), mas com p95 **`7.04×` maior** (`900.50 µs`) e `1622.7` msg/s.
- **`brotli-11`** chega a `92.87%` (`2032` bytes). Comparado ao `gzip-1`, são apenas **`+3.95` pontos percentuais** a mais de redução (`1126` bytes), mas a latência p95 é **`518.90×` pior** (`66408.78 µs`, ~66 ms por mensagem!) e o throughput cai **`698.86×`**, para **`15.4` msg/s** em 1 core.
- Mesmo comparando `brotli-6` com `brotli-11`, o ganho é de míseros `+1.25` pp (`358` bytes) em troca de **`73.75×`** mais latência no p95.

Para deixar a conta de infraestrutura concreta (apenas uma divisão linear `30,000 / msg/s`, sem contar serialização JSON, rede ou escalonador):

- `gzip-1`: **~2.79 cores**
- `gzip-4`: **~5.20 cores**
- `brotli-1`: **~3.27 cores**
- `brotli-4`: **~11.53 cores**
- `brotli-6`: **~18.49 cores**
- `gzip-9`: **~35.06 cores**
- `brotli-11`: **~1948.05 cores**

A discussão deixa de ser "quantos bytes a mais eu economizo?" e vira "quantos servidores de CPU eu quero pagar para tirar o último 1%?".

---

## E os payloads pequenos (`small`, 201 bytes)?

No tick de `201` bytes, os números mostram outro erro comum: comprimir tudo indiscriminadamente.

- **`gzip-1`** e **`brotli-1`** economizam exatamente `20` bytes (`9.95%`), levando o payload para `181` bytes. Em `gzip-4` e `gzip-9`, a economia trava em `21` bytes (`10.45%`) porque o cabeçalho e o *framing* do formato consomem boa parte do espaço.
- **`brotli-4`** e **`brotli-6`** se saem melhor em taxa (`26.87%` e `28.86%`, graças ao dicionário estático embutido), mas continuam economizando apenas `54` a `58` bytes por mensagem — pagando `41.54 µs` e `36.86 µs` no p95.
- **`brotli-11`** economiza `66` bytes (`32.84%`) e despenca para `862.7` msg/s com `1361.28 µs` no p95.

Vale lembrar que o `small` deste teste tem `201` bytes. Em eventos ainda mais curtos (abaixo de ~100–120 bytes) ou com dados menos repetitivos, o cabeçalho do codec faz a redução ficar **negativa** — a mensagem sai maior do que entrou. E no `gzip-4` vs. `gzip-9` para `small`, o tamanho comprimido foi idêntico (`180` B); a pequena variação de p95 (`39.33 µs` vs. `37.05 µs`) vem do ruído normal do SO nessa faixa de dezenas de microssegundos.

---

## Regra prática para produção

Com base nos dados medidos:

1. **Comece em `gzip-1` (ou `gzip-2` se quiser testar).** Ele captura `88.92%` de redução no payload `large` com `127.98 µs` de p95 e `10762.4` msg/s por core. Em geral, só considere `brotli-4`/`brotli-6` se o custo de egress por GB for muito maior do que o custo de CPU adicional.
2. **Fuja de `gzip-9` e `brotli-11` no caminho quente.** Eles pertencem a pré-compressão de assets estáticos, não a streaming de alta frequência.
3. **Defina um *threshold* mínimo de payload.** Não comprima eventos de ~200 bytes um a um. Se quiser comprimir mensagens pequenas, agrupe-as em *batches* (onde as chaves repetidas voltarem a render ~90% de redução) ou deixe passar sem compressão.
4. **Reutilize writers e buffers (`Reset`), mas controle o uso de memória.** Criar um novo `gzip.Writer` ou `brotli.Writer` por mensagem transforma um problema de compressão em um problema de alocação de memória e pressão de GC. Por outro lado, manter um writer dedicado preso a cada conexão WebSocket aberta também consome memória relevante por conexão (especialmente no Brotli, cujo estado interno é maior) — em servidores com alta concorrência, prefira compartilhar instâncias via `sync.Pool` ou um pool limitado.
5. **Olhe além de Gzip e Brotli quando o gargalo crescer.** Se CPU e banda continuarem apertando, vale avaliar **Zstandard (`zstd`)** — que costuma equilibrar melhor velocidade e taxa em streaming — ou abandonar JSON no fio em favor de formatos binários com schema como **Protobuf** ou **MessagePack**, que já eliminam as chaves repetidas antes mesmo da compressão.

---

## Como reproduzir

```bash
# Clonar e executar benchmark + geração de gráficos
git clone https://github.com/Otavio-Emanoel/go-brotli-vs-gzip-bench.git
cd go-brotli-vs-gzip-bench
make all

# Ou em etapas separadas:
make bench   # roda go run ./cmd/bench e atualiza results/*.csv, .json e .txt
make charts  # roda python3 scripts/generate_charts.py (requer Playwright + Chromium/Chrome)
```

Os arquivos de saída ficam versionados em `results/` para comparação entre máquinas e versões do Go.
