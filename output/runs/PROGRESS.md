# Avanzamento

Una riga per run (`code/tools/compare.py --progress`). known = 5 PDF con silver e file carrier (accuratezza sul silver); unseen = 15 PDF mai visti, senza file carrier (solo controlli). Medie sui PDF; Definizioni e Avvisi sono somme.

| Run | Insieme | Data | Commit | PDF | Blocchi F1 | Titoli F1 | Definizioni F1 | Testo conservato | Verbatim | Numerazione | Def. sospette | Margini residui | Definizioni | Avvisi |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 00_baseline | known | 2026-12-01 | 818bf02* | 5 | 0,877 | 0,824 | 0,966 | 0,992 | 0,982 | 0,795 | 0,190 | 0,001 | 551 | 10 |
| 00_baseline | unseen | 2026-12-01 | 818bf02* | 15 | – | – | – | 0,993 | 0,957 | 0,777 | 0,141 | 0,002 | 941 | 37 |
| 00_baseline | unseen2 | 2026-12-01 | 2f3d2ee* | 8 | – | – | – | 0,997 | 0,971 | 0,895 | 0,085 | 0,000 | 464 | 15 |
| 01_checks | known | 2026-12-01 | 21c25c5* | 5 | 0,877 | 0,824 | 0,966 | 0,995 | 0,985 | 0,809 | 0,029 | 0,001 | 551 | 9 |
| 01_checks | unseen | 2026-12-01 | 21c25c5* | 15 | – | – | – | 0,996 | 0,967 | 0,830 | 0,132 | 0,002 | 941 | 26 |
| 02_rules | known | 2026-12-01 | e6e3488* | 5 | 0,877 | 0,827 | 0,966 | 0,995 | 0,987 | 0,816 | 0,029 | 0,001 | 551 | 7 |
| 02_rules | unseen | 2026-12-01 | e6e3488* | 15 | – | – | – | 0,998 | 0,987 | 0,996 | 0,121 | 0,000 | 913 | 17 |
| 03_glossary_model | known | 2026-12-01 | 2f3d2ee* | 5 | 0,880 | 0,827 | 0,973 | 0,995 | 0,987 | 0,816 | 0,027 | 0,001 | 546 | 6 |
| 03_glossary_model | unseen | 2026-12-01 | 2f3d2ee* | 15 | – | – | – | 0,998 | 0,987 | 0,996 | 0,038 | 0,000 | 999 | 15 |
| 03b_glossary_prompt | known | 2026-12-01 | 2f3d2ee* | 5 | 0,877 | 0,827 | 0,966 | 0,995 | 0,987 | 0,816 | 0,029 | 0,001 | 551 | 7 |
| 03b_glossary_prompt | unseen | 2026-12-01 | 2f3d2ee* | 15 | – | – | – | 0,998 | 0,987 | 0,996 | 0,092 | 0,000 | 1173 | 19 |
| 04_dynamic | known | 2026-12-01 | 2f3d2ee* | 5 | 0,877 | 0,827 | 0,966 | 0,995 | 0,987 | 0,859 | 0,029 | 0,000 | 551 | 7 |
| 04_dynamic | unseen | 2026-12-01 | 2f3d2ee* | 15 | – | – | – | 0,998 | 0,987 | 0,976 | 0,048 | 0,000 | 836 | 20 |
| 05_text_bbox | known | 2026-12-01 | 2f3d2ee* | 5 | 0,877 | 0,827 | 0,966 | 0,997 | 0,993 | 0,816 | 0,012 | 0,001 | 531 | 5 |
| 05_text_bbox | unseen | 2026-12-01 | 2f3d2ee* | 15 | – | – | – | 0,999 | 0,987 | 0,983 | 0,161 | 0,000 | 945 | 17 |
| 05_text_bbox | unseen2 | 2026-12-01 | 2f3d2ee* | 8 | – | – | – | 0,999 | 0,991 | 0,891 | 0,085 | 0,000 | 456 | 12 |
| 06_dynamic | known | 2026-12-01 | 2f3d2ee* | 5 | 0,877 | 0,827 | 0,966 | 0,997 | 0,993 | 0,859 | 0,012 | 0,000 | 531 | 5 |
| 06_dynamic | unseen | 2026-12-01 | 2f3d2ee* | 15 | – | – | – | 0,999 | 0,987 | 0,944 | 0,055 | 0,000 | 753 | 19 |
| 07_dynamic_all | known | 2026-12-01 | 2f3d2ee* | 5 | 0,877 | 0,827 | 0,966 | 0,997 | 0,993 | 0,816 | 0,012 | 0,000 | 539 | 5 |
| 07_dynamic_all | unseen | 2026-12-01 | 2f3d2ee* | 15 | – | – | – | 0,999 | 0,987 | 0,983 | 0,063 | 0,000 | 1069 | 17 |
| 07_dynamic_all | unseen2 | 2026-12-01 | 2f3d2ee* | 8 | – | – | – | 0,999 | 0,992 | 0,891 | 0,088 | 0,000 | 441 | 12 |

\* = commit con modifiche locali non ancora committate.
