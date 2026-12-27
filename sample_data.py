"""Sample figures from the design spec, for values the app does not hold yet.

Served by GET /sample (token required) and always shown tagged SAMPLE. None of
these are results, prices or model settings.
"""
SAMPLE = {
    "locked": 3.40, "floor": 3.20, "model": "34.1%", "wilson": "29.8% to 38.7%", "n": "412",
    "stake": "1.2% of bank", "stakeShort": "1.2%", "moveTo": 3.40, "movement": "3.60 to 3.40",
    "anomaly": 38, "bank": "AUD 1,000",
    "operators": [["TABtouch", 3.40], ["Sportsbet", 3.30], ["Ladbrokes", 3.20]],
    "gates": [["Sample Size", "n=412"], ["Wilson Interval", "29.8% to 38.7%"],
              ["Price vs Floor", "Locked 3.40, Floor 3.20"], ["Price Movement", "3.60 to 3.40"],
              ["Market Liquidity", ""], ["Conditions", ""], ["Operator Price Available", "TABtouch 3.40"],
              ["Anomaly Detection", "38/100, below 75"],
              ["Falsifier Clear", "See Falsifier block on Card Detail"]],
    "ledger": [["27 Dec", "ASC R6", 3.40, None, None, "Pending", "Paper stake 1.2% of bank"],
               ["26 Dec", "ASC R4", 3.40, 3.10, 9.7, "Win", "+AUD 24.00"],
               ["26 Dec", "BEL R7", 2.85, 3.00, -5.0, "Loss", "\u2212AUD 8.00"],
               ["25 Dec", "CAN R8", 4.60, 4.20, 9.5, "Win", "+AUD 54.00"]],
}
