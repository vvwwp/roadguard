# M9 graph-sampling sensitivity

The matrix varies five deterministic seeds and five OD budgets on the normal and critical-edge-deletion golden candidates.

| Requested OD pairs | Seeds | Normal clean | Network impact detected | RG303 detected |
|---:|---:|---:|---:|---:|
| 10 | 5 | 5 / 5 | 4 / 5 | 4 / 5 |
| 25 | 5 | 5 / 5 | 5 / 5 | 5 / 5 |
| 50 | 5 | 5 / 5 | 5 / 5 | 5 / 5 |
| 100 | 5 | 5 / 5 | 5 / 5 | 5 / 5 |
| 300 | 5 | 5 / 5 | 5 / 5 | 5 / 5 |

The 10-pair budget misses the injected network impact for one frozen seed. At 100 and 300 requested pairs this micro-network exhausts all 56 reachable ordered pairs. These results are regression evidence, not a production sampling recommendation.
