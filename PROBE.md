{'seriesId': 4} -> 200 [('nba-champ-2027-06-18-w', 30), ('nba-eastconf-2027-05-19-w', 15), ('nba-westconf-2027-05-29-w', 15), ('nba-mvp-2027-05-17-w', 33), ('nba-2027-04-11-bestrecord', 30), ('nba-eastseed1-2027-04-11-w', 15)]
{'series_id': 4} -> 200 [('nba-champ-2027-06-18-w', 30), ('nba-eastconf-2027-05-19-w', 15), ('nba-westconf-2027-05-29-w', 15), ('nba-mvp-2027-05-17-w', 33), ('nba-2027-04-11-bestrecord', 30), ('nba-eastseed1-2027-04-11-w', 15)]
{'series': 4} -> 200 [('mls-winner-2026-11-07', 11), ('ufc-lightw-2026-12-31-champ', 11), ('ufc-welterw-2026-12-31-champ', 11), ('ufc-middlew-2026-12-31-champ', 8), ('ufc-lightheavyw-2026-12-31-champ', 10), ('ufc-heavyw-2026-12-31-champ', 11)]
{'tagId': 5} -> 200 [('mls-winner-2026-11-07', 11), ('ufc-lightw-2026-12-31-champ', 11), ('ufc-welterw-2026-12-31-champ', 11), ('ufc-middlew-2026-12-31-champ', 8), ('ufc-lightheavyw-2026-12-31-champ', 10), ('ufc-heavyw-2026-12-31-champ', 11)]
{'tag_id': 5} -> 200 [('mls-winner-2026-11-07', 11), ('ufc-lightw-2026-12-31-champ', 11), ('ufc-welterw-2026-12-31-champ', 11), ('ufc-middlew-2026-12-31-champ', 8), ('ufc-lightheavyw-2026-12-31-champ', 10), ('ufc-heavyw-2026-12-31-champ', 11)]
{'tags': 5} -> 200 [('mls-winner-2026-11-07', 11), ('ufc-lightw-2026-12-31-champ', 11), ('ufc-welterw-2026-12-31-champ', 11), ('ufc-middlew-2026-12-31-champ', 8), ('ufc-lightheavyw-2026-12-31-champ', 10), ('ufc-heavyw-2026-12-31-champ', 11)]
{'sport': 'nba'} -> 200 [('mls-winner-2026-11-07', 11), ('ufc-lightw-2026-12-31-champ', 11), ('ufc-welterw-2026-12-31-champ', 11), ('ufc-middlew-2026-12-31-champ', 8), ('ufc-lightheavyw-2026-12-31-champ', 10), ('ufc-heavyw-2026-12-31-champ', 11)]
{'league': 'nba'} -> 200 [('mls-winner-2026-11-07', 11), ('ufc-lightw-2026-12-31-champ', 11), ('ufc-welterw-2026-12-31-champ', 11), ('ufc-middlew-2026-12-31-champ', 8), ('ufc-lightheavyw-2026-12-31-champ', 10), ('ufc-heavyw-2026-12-31-champ', 11)]
{'category': 'sports', 'query': 'Suns'} -> 200 [('mls-winner-2026-11-07', 11), ('ufc-lightw-2026-12-31-champ', 11), ('ufc-welterw-2026-12-31-champ', 11), ('ufc-middlew-2026-12-31-champ', 8), ('ufc-lightheavyw-2026-12-31-champ', 10), ('ufc-heavyw-2026-12-31-champ', 11)]
{'query': 'Suns'} -> 200 [('mls-winner-2026-11-07', 11), ('ufc-lightw-2026-12-31-champ', 11), ('ufc-welterw-2026-12-31-champ', 11), ('ufc-middlew-2026-12-31-champ', 8), ('ufc-lightheavyw-2026-12-31-champ', 10), ('ufc-heavyw-2026-12-31-champ', 11)]
{'search': 'Suns'} -> 200 [('mls-winner-2026-11-07', 11), ('ufc-lightw-2026-12-31-champ', 11), ('ufc-welterw-2026-12-31-champ', 11), ('ufc-middlew-2026-12-31-champ', 8), ('ufc-lightheavyw-2026-12-31-champ', 10), ('ufc-heavyw-2026-12-31-champ', 11)]
{'slug': 'nba-sac-phx-2026-12-02'} -> 200 []
{'eventType': 'game'} -> 200 [('mls-winner-2026-11-07', 11), ('ufc-lightw-2026-12-31-champ', 11), ('ufc-welterw-2026-12-31-champ', 11), ('ufc-middlew-2026-12-31-champ', 8), ('ufc-lightheavyw-2026-12-31-champ', 10), ('ufc-heavyw-2026-12-31-champ', 11)]
{'type': 'game'} -> 200 [('mls-winner-2026-11-07', 11), ('ufc-lightw-2026-12-31-champ', 11), ('ufc-welterw-2026-12-31-champ', 11), ('ufc-middlew-2026-12-31-champ', 8), ('ufc-lightheavyw-2026-12-31-champ', 10), ('ufc-heavyw-2026-12-31-champ', 11)]
GET /v1/sports/nba/events -> 400 {"code":3, "message":"The server was unable to process your request.", "details":[]}
GET /v1/series/4/events -> 404 {"code":5, "message":"The server was unable to process your request.", "details":[]}
GET /v1/events/sport/nba -> 404 {"code":5, "message":"The server was unable to process your request.", "details":[]}
GET /v1/games -> 404 {"code":5, "message":"The server was unable to process your request.", "details":[]}
GET /v1/sports/nba/games -> 404 {"code":5, "message":"The server was unable to process your request.", "details":[]}

game-like events: 92

nba-mem-det-2026-12-02 | MEM Grizzlies vs. DET Pistons | 594 markets
  spreads: 118  e.g. asc-nba-mem-det-2026-12-02-pos-32pt5 | Will the MEM Grizzlies cover 32.5 vs the DET Pistons in MEM Grizzlies vs. DET Pistons? | ["+32.50","-32.50"]
  props: 288  e.g. astatc-nba-mem-det-2026-12-02-reb-austho-gte2 | Will Ausar Thompson record at least 2 total rebounds in MEM Grizzlies vs. DET Pistons? | ["Yes","No"]
  totals: 187  e.g. tsc-nba-mem-det-2026-12-02-188pt5 | Will the total in MEM Grizzlies vs. DET Pistons be more than 188.5? | ["Over","Under"]
  moneyline: 1  e.g. aec-nba-mem-det-2026-12-02 | Who will win in the upcoming basketball event MEM Grizzlies vs DET Pistons scheduled for December 3, 2026 at 12:00 AM UTC? | ["Grizzlies","Pistons"]

nba-den-phi-2026-12-02 | DEN Nuggets vs. PHI 76ers | 558 markets
  spreads: 117  e.g. asc-nba-den-phi-2026-12-02-fh-pos-14pt5 | Will the DEN Nuggets cover +14.5 vs the PHI 76ers in the first half of DEN Nuggets vs. PHI 76ers? | ["+14.50","-14.50"]
  props: 251  e.g. astatc-nba-den-phi-2026-12-02-reb-nikjok-gte2 | Will Nikola Jokic record at least 2 total rebounds in DEN Nuggets vs. PHI 76ers? | ["Yes","No"]
  totals: 189  e.g. tsc-nba-den-phi-2026-12-02-tt-den-fg-98pt5 | Will DEN Nuggets score more than 98.5 points in DEN Nuggets vs. PHI 76ers? | ["Over","Under"]
  moneyline: 1  e.g. aec-nba-den-phi-2026-12-02 | Who will win in the upcoming basketball event DEN Nuggets vs PHI 76ers scheduled for December 3, 2026 at 12:00 AM UTC? | ["Nuggets","76ers"]

nba-cha-bos-2026-12-02 | CHA Hornets vs. BOS Celtics | 681 markets
  spreads: 118  e.g. asc-nba-cha-bos-2026-12-02-pos-38pt5 | Will the CHA Hornets cover 38.5 vs the BOS Celtics in CHA Hornets vs. BOS Celtics? | ["+38.50","-38.50"]
  totals: 189  e.g. tsc-nba-cha-bos-2026-12-02-tt-bos-fg-91pt5 | Will BOS Celtics score more than 91.5 points in CHA Hornets vs. BOS Celtics? | ["Over","Under"]
  props: 373  e.g. astatc-nba-cha-bos-2026-12-02-pts-graall-gte5 | Will Grayson Allen record at least 5 points in CHA Hornets vs. BOS Celtics? | ["Yes","No"]
  moneyline: 1  e.g. aec-nba-cha-bos-2026-12-02 | Who will win in the upcoming basketball event CHA Hornets vs BOS Celtics scheduled for December 3, 2026 at 12:30 AM UTC? | ["Hornets","Celtics"]