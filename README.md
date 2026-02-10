# NBA Props Chat (Local, Free)

Local NBA chatbot that pulls player game logs and daily prop lines, then uses the Groq API to answer questions.

## Setup
1. Install Python 3.11+
2. Install dependencies

```powershell
pip install -r requirements.txt
```

3. Create a `.env` file from `.env.example` and set `ODDS_API_KEY` and `GROQ_API_KEY`

## Run
Interactive CLI:

```powershell
python -m app.cli
```

Example question:
`what is the best line for steph curry points in last 10 games`

## Daily Updates (Optional)
Use Windows Task Scheduler to run these once per day:

```powershell
python scripts/fetch_nba.py --players "Stephen Curry,LeBron James" --last-n 10
python scripts/fetch_odds.py --players "Stephen Curry,LeBron James" --stat points
```

## Notes
- This project uses the Groq API. Usage depends on your Groq plan.
- Odds data is pulled from your configured public odds provider.
