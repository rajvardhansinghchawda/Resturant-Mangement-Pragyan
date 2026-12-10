# Desi Rasoi pilot: go-live checklist

Before Desi Rasoi bills real customers (build plan §15). **Settings → Go-live checklist** in the app
checks the items marked *(app)* for you. Everything else is checked by a person.

| ✔ | What | Who | How to check |
| --- | --- | --- | --- |
| ☐ | Restaurant profile, GSTIN, FSSAI, address are real *(app)* | Owner | Settings → Business profile. The seed's sample values must all be replaced. |
| ☐ | Tax setup checked by the accountant; "Tax setup verified" ticked *(app)* | Accountant, owner | Settings → Tax. Also confirm the inclusive-tax rounding (decision D6). |
| ☐ | Invoice prefix and financial year confirmed *(app)* | Accountant | Settings → Invoice numbering. Format `DRV/2627/00123`. |
| ☐ | Full menu, prices, variants, modifiers checked against a printed menu | Owner | Menu |
| ☐ | Every item mapped to a kitchen station | Owner | Menu → item |
| ☐ | Tables and areas match the floor | Manager | Settings → Floor & kitchen |
| ☐ | Each person has their own login and the right role; managers have PINs | Owner | Staff accounts are added through the API (no screen yet); each manager sets a PIN at Account → PIN. |
| ☐ | Discount limits and approval thresholds set | Owner | Settings → Outlets |
| ☐ | Recipes for at least the 20 best sellers | Chef, owner | Inventory → Recipes; coverage % is on the same screen |
| ☐ | Opening stock entered for every recipe ingredient | Inventory | Inventory → Receive goods |
| ☐ | Bill, KOT and Z-report test prints look right on the restaurant's printers | Manager | Print one of each at 58/80 mm |
| ☐ | Counter PC, kitchen screen and waiter phones work on the restaurant's Wi-Fi | Manager | Take one order end to end |
| ☐ | Accountant has checked a printed 80 mm bill and an A4 bill | Accountant | |
| ☐ | A backup ran and a restore drill passed **on the production server** | Technical | [Backup and restore](BACKUP_AND_RESTORE.md) |
| ☐ | Staff trained, 30 minutes per role | Manager | [Staff guide](STAFF_GUIDE.md) |
| ☐ | 2–3 days run **in parallel** with the current system; day-end totals compared every night | Owner | Sheet below |

## Onboarding on a new server

```sh
docker compose exec backend python manage.py provision_tenant \
  --slug desirasoi --name "Desi Rasoi" --owner-email <owner's email>
```

The owner gets a "set your password" email. `seed_desi_rasoi` fills in the sample floor,
menu and recipes; on a real server use it only if you then check every value against the
restaurant's own, because it also records sample opening stock.

## Parallel-run sheet

Each night: close all cash drawers, open **Reports → Day-end**, close the day, print the
Z-report, and compare with the current system.

| Date | Bills (new / old) | Total billed (new / old) | Cash counted | UPI (new / UPI app) | Difference explained | Signed |
| --- | --- | --- | --- | --- | --- | --- |
| | | | | | | |
| | | | | | | |
| | | | | | | |

The pilot passes when the totals match, or every difference is explained, on a full
service day.

## If something goes wrong during service

Keep billing on the current system and write down what happened: the time, who, which
screen, and the order or bill number. Nothing in the new system needs to be deleted;
mistakes are corrected with a void or a refund.
