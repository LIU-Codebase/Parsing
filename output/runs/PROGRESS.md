# Avanzamento

Una riga per run (`code/tools/compare.py --progress`). known = 5 PDF con silver e file carrier (accuratezza sul silver); unseen = 15 PDF mai visti, senza file carrier (solo controlli). Medie sui PDF; Definizioni e Avvisi sono somme.

| Run | Insieme | Data | Commit | PDF | Blocchi F1 | Titoli F1 | Definizioni F1 | Testo conservato | Verbatim | Numerazione | Def. sospette | Margini residui | Definizioni | Avvisi |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 00_baseline | known | 2026-12-01 | 818bf02* | 5 | 0,877 | 0,824 | 0,966 | 0,992 | 0,982 | 0,795 | 0,190 | 0,001 | 551 | 10 |
| 00_baseline | unseen | 2026-12-01 | 818bf02* | 15 | – | – | – | 0,993 | 0,957 | 0,777 | 0,141 | 0,002 | 941 | 37 |
| 01_checks | known | 2026-12-01 | 21c25c5* | 5 | 0,877 | 0,824 | 0,966 | 0,995 | 0,985 | 0,809 | 0,029 | 0,001 | 551 | 9 |
| 01_checks | unseen | 2026-12-01 | 21c25c5* | 15 | – | – | – | 0,996 | 0,967 | 0,830 | 0,132 | 0,002 | 941 | 26 |
| 02_rules | known | 2026-12-01 | e6e3488* | 5 | 0,877 | 0,827 | 0,966 | 0,995 | 0,987 | 0,816 | 0,029 | 0,001 | 551 | 7 |
| 02_rules | unseen | 2026-12-01 | e6e3488* | 15 | – | – | – | 0,998 | 0,987 | 0,996 | 0,121 | 0,000 | 913 | 17 |

\* = commit con modifiche locali non ancora committate.
