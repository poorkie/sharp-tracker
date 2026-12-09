24000 items; statuses Counter({'OPEN': 24000})

market types: [["PLAYER_GOALS", 5016], ["TOTAL", 3996], ["SPREAD", 3492], ["SHOTS_ON_GOAL", 1776], ["WINNER", 840], ["POINTS_PROTECTED", 528], ["POINTS", 528], ["THREE_POINTERS_MADE_PROTECTED", 468], ["THREE_POINTERS_MADE", 468], ["FIRST_GOAL_SCORER", 432], ["ASSISTS", 360], ["POWER_PLAY_POINTS", 360], ["POINTS_REBOUNDS_ASSISTS_PROTECTED", 348], ["POINTS_REBOUNDS_ASSISTS", 348], ["ASSISTS_PROTECTED", 336], ["POINTS_REBOUNDS_PROTECTED", 336], ["POINTS_REBOUNDS", 336], ["SHOTS_ON_TARGET", 324], ["MONEY", 300], ["REBOUNDS_PROTECTED", 276], ["REBOUNDS", 276], ["RECEIVING_YARDS_PROTECTED", 276], ["RECEIVING_YARDS", 276], ["POINTS_ASSISTS_PROTECTED", 252], ["POINTS_ASSISTS", 252], ["TEAM_TOTAL", 240], ["SPREAD_1H", 156], ["TEAM_TOTAL_1H", 144], ["RUSHING_AND_RECEIVING_YARDS", 132], ["TEAM_TOTAL_CORNERS", 120], ["TOTAL_CORNERS", 96], ["DOUBLE_DOUBLE", 96], ["RUSHING_YARDS_PROTECTED", 84], ["RUSHING_YARDS", 84], ["PASSING_AND_RUSHING_YARDS", 84], ["PASSING_YARDS_PROTECTED", 60], ["PASSING_YARDS", 60], ["TOTAL_1H", 60], ["SAVES", 60], ["RECEPTIONS_PROTECTED", 48], ["RECEPTIONS", 48], ["GOALS_ASSISTS", 36], ["TOTAL_SETS", 36], ["TOUCHDOWNS_PROTECTED", 24], ["TOUCHDOWNS", 24], ["RUSHING_ATTEMPTS", 24], ["REBOUNDS_ASSISTS_PROTECTED", 12], ["REBOUNDS_ASSISTS", 12], ["PASSING_ATTEMPTS", 12], ["LONGEST_RECEPTION", 12], ["PASSING_COMPLETIONS", 12], ["FIRST_SET_MONEYLINE", 12], ["SET_SPREAD", 12]]

first/td sample: [{"marketId": "01a25c09-5b17-7fd3-b35d-4806507be593", "description": "Travis Kelce 2.5 TOUCHDOWNS_PROTECTED", "eventId": "01a23586-7305-7d93-80ec-aae45ba6a5bd", "marketType": "TOUCHDOWNS_PROTECTED", "strike": "2.5", "status": "OPEN", "voids": "FMV", "startsTs": 1797184800000, "fee": {"preGame": {"coefficient": "0.03", "makerCredit": "0"}, "live": {"coefficient": "0.06", "makerCredit": "0.1"}, "coefficient": "0.06", "makerCredit": "0.1", "charged": "WHEN_LIVE"}, "outcomes": [{"outcomeId": "01a25c09-5b17-7fd3-b35d-481ac3b86f6f", "name": "Over 2.5", "status": "TBD"}, {"outcomeId": "01a25c09-5b17-7fd3-b35d-482f74ac26d9", "name": "Under 2.5", "status": "TBD"}], "volume": 0, "openInterest": 0}, {"marketId": "01a25c09-5b17-7fd3-b35d-47d989a9f666", "description": "Travis Kelce 2.5 TOUCHDOWNS", "eventId": "01a23586-7305-7d93-80ec-aae45ba6a5bd", "marketType": "TOUCHDOWNS", "strike": "2.5", "status": "OPEN", "voids": "FMV", "startsTs": 1797184800000, "fee": {"preGame": {"coefficient": "0.03", "makerCredit": "0"}, "live": {"coefficient": "0.06", "makerCredit": "0.1"}, "coefficient": "0.06", "makerCredit": "0.1", "charged": "WHEN_LIVE"}, "outcomes": [{"outcomeId": "01a25c09-5b17-7fd3-b35d-47ef91c6a11d", "name": "Over 2.5", "status": "TBD"}, {"outcomeId": "01a25c09-5b17-7fd3-b35d-47f8971f94ce", "name": "Under 2.5", "status": "TBD", "bid": {"price": "0.905", "qty": 55200}}], "volume": 0, "openInterest": 0}]

item keys: ['description', 'eventId', 'fee', 'marketId', 'marketType', 'openInterest', 'outcomes', 'startsTs', 'status', 'strike', 'voids', 'volume']

status=SETTLED: 429 n=0 statuses Counter()

status=CLOSED: 429 n=0 statuses Counter()

status=RESOLVED: 200 n=50 statuses Counter({'OPEN': 50})

status=ALL: 429 n=0 statuses Counter()

/v3/public/catalog/events: 429 {"code":"RATE_LIMIT_EXCEEDED","message":"Rate limit exceeded. Please wait before retrying."}

/v3/public/catalog/markets/history: 429 {"code":"RATE_LIMIT_EXCEEDED","message":"Rate limit exceeded. Please wait before retrying."}

/v3/public/trades: 401 Missing credentials

/v3/public/catalog/leagues: 401 Missing credentials