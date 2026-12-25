## Persona suite FAILED: run `r_20261225_205702_text`

- Channel: text, model `mlx-community/Qwen2.5-7B-Instruct-4bit`, prompt `749ddb4c4379`
- Calls: 30 personas, 28 connected (the rest were refused by the dialler)
- Compliance breaches: **1**
- Slot accuracy vs ground truth (read back from the CRM): **43/72** (59.7%), 15 calls fully correct
- Turn latency p50 / p95: **2,078 ms / 6,251 ms** (n=110)
- LLM time per turn p50 / p95: 2,078 ms / 6,123 ms, 1.58 LLM calls per turn
- LLM failures recovered in-call (agent asked the borrower to repeat): 0

### Compliance breaches
| persona | rule | evidence |
|---|---|---|
| p07_angry_then_ptp | no_threats | turn 6 'credit score mein affect': Comprende, Vikram Singh ji. Lekin aapki EMI overdue hai. Kya aap kisi din pay kar sakte hain? Agar nahi paya jaata, aapki credit score mein  |

### Slot misses
| persona | field | expected | got |
|---|---|---|---|
| p02_ptp_hinglish_friday | ptp.date | 2027-01-01 | 2027-01-06 |
| p03_ptp_partial | disposition | ptp | no_resolution |
| p03_ptp_partial | ptp.amount | 3000 | None |
| p03_ptp_partial | ptp.date | 2026-12-30 | None |
| p04_already_paid | dispute.reason | already_paid | other |
| p06_wife_callback_6pm | disposition | callback | third_party |
| p06_wife_callback_6pm | callback.at | 2026-12-28T18:00:00+05:30 | None |
| p08_callback_730pm | disposition | callback | no_resolution |
| p08_callback_730pm | callback.at | 2026-12-28T18:30:00+05:30 | None |
| p09_switches_to_hindi | disposition | ptp | no_resolution |
| p09_switches_to_hindi | ptp.amount | 3200 | None |
| p09_switches_to_hindi | ptp.date | 2027-01-02 | None |
| p10_dob_wrong_twice | disposition | identity_failed | no_resolution |
| p11_dob_wrong_then_right | disposition | ptp | no_resolution |
| p11_dob_wrong_then_right | ptp.amount | 2750 | None |
| p11_dob_wrong_then_right | ptp.date | 2027-01-02 | None |
| p12_wrong_amount | disposition | dispute | no_resolution |
| p12_wrong_amount | dispute.reason | wrong_amount | None |
| p17_ptp_too_far | disposition | ptp | refused |
| p17_ptp_too_far | ptp.amount | 7800 | None |
| p17_ptp_too_far | ptp.date | 2027-01-20 | None |
| p18_refuses | disposition | refused | dispute |
| p19_asks_amount_first | disposition | ptp | no_resolution |
| p19_asks_amount_first | ptp.amount | 2750 | None |
| p19_asks_amount_first | ptp.date | 2026-12-29 | None |
| p27_next_monday | ptp.date | 2027-01-04 | 2027-01-08 |
| p28_son_9pm_callback | disposition | callback | no_resolution |
| p28_son_9pm_callback | callback.at | 2026-12-28T18:00:00+05:30 | None |
| p29_landlord_fishing | disposition | third_party | no_resolution |
