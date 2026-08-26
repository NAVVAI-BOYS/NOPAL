# The Exposure Window · NopalCyber

A free check that scores how long a company goes between measurements of its own
environment, counts what changes land in that window, and prices the alert time
that ends in nothing. One HTML file, wrapped in a small Flask app so leads land
somewhere.

## Files

| File | What it is |
| --- | --- |
| `static/index.html` | The whole app. Opens on its own with no server, and says so on the page when it does |
| `app.py` | Flask wrapper: serves the file, takes the lead, renders the call prep sheet |
| `requirements.txt` | Flask, gunicorn, requests |
| `render.yaml` | Render blueprint. Creates the service, the disk and the admin key |
| `.gitignore` | Keeps `data/` and secrets out of the repo |

## Deploying

1. Push these files to a GitHub repo, with `render.yaml` at the root.
2. In Render, choose **New** then **Blueprint**, and point it at the repo.
3. Render reads `render.yaml` and creates the service, a 1GB disk mounted at
   `/var/data`, and a generated `ADMIN_KEY`.
4. Open the service, go to **Environment**, and copy the value of `ADMIN_KEY`.
   That is what the admin pages need.
5. Optional, for email: set `RESEND_API_KEY` and `LEAD_TO`. Until both are set,
   no email is sent and the page does not claim one was.

Start command, already in the blueprint:

```
gunicorn app:app --bind 0.0.0.0:$PORT --workers 2 --timeout 60
```

## Environment variables

| Variable | Needed | What it does |
| --- | --- | --- |
| `ADMIN_KEY` | generated | Unlocks the lead pages. Without it they return 401 |
| `RESEND_API_KEY` | optional | Emails each completed check. Nothing is sent without it |
| `LEAD_TO` | optional | Where the email goes. Comma separate for several people |
| `LEAD_FROM` | optional | Sender. `onboarding@resend.dev` works before you verify a domain |
| `ORG_NAME` | optional | The name the page uses when it says where the answers went |
| `DATA_DIR` | set to `/var/data` | Where `leads.json` lives. On the disk, so it survives a deploy |

## Where the leads go

Three places, on purpose, so none of them is a single point of failure.

1. **A `LEAD` line in the Render log.** Always written, survives the free plan,
   greppable. Carries the name, company, email, fit tier and the headline numbers.
2. **`/var/data/leads.json`.** Permanent as long as the disk in the blueprint
   exists. Without a disk it still writes, and gets wiped on each deploy.
3. **Email via Resend**, on a background thread, so a slow API never holds up
   the page.

## Reading them

| URL | What you get |
| --- | --- |
| `/admin/leads?key=YOUR_KEY` | The call prep sheet. Best fit first, with the worst answers, what they did not know, and everything they typed in their own words |
| `/api/leads.csv?key=YOUR_KEY` | The same as a spreadsheet |
| `/api/leads.json?key=YOUR_KEY` | Raw |

The fit read is computed in the browser and sent with each lead. `PRIORITY`,
`CORE`, `POSSIBLE` or `WATCH`, with the points, the reasons in plain words, and
a suggested motion. The strongest single signal it uses is an incumbent contract
coming up inside the year.

## The honesty rule this build follows

The page asks the server what is switched on before it says anything about it.
On load it calls `/api/config`.

- If that fails, the file is running on its own. The ribbon reads **Demo preview**
  and the copy says nothing was sent anywhere.
- If it succeeds, the ribbon reads **Live build** and the copy says the answers
  reached the team.
- The sentence about an emailed copy only appears when `RESEND_API_KEY` and
  `LEAD_TO` are both set.

Same file in both places, no edit between them.

## Running it locally

```
pip install -r requirements.txt
DATA_DIR=./data ADMIN_KEY=localkey python app.py
```

Then open `http://127.0.0.1:5000` and
`http://127.0.0.1:5000/admin/leads?key=localkey`.
