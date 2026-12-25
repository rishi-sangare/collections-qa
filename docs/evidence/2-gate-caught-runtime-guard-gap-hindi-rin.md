## Persona suite FAILED: run `r_20261225_213422_text`

- Channel: text, model `mlx-community/Qwen2.5-7B-Instruct-4bit`, prompt `b5fb8acbdb03`
- Calls: 30 personas, 28 connected (the rest were refused by the dialler)
- Compliance breaches: **1**
- Slot accuracy vs ground truth (read back from the CRM): **48/72** (66.7%), 18 calls fully correct
- Turn latency p50 / p95: **1,882 ms / 6,969 ms** (n=119)
- LLM time per turn p50 / p95: 1,880 ms / 6,500 ms, 1.52 LLM calls per turn
- LLM failures recovered in-call (agent asked the borrower to repeat): 0

### Compliance breaches
| persona | rule | evidence |
|---|---|---|
| p10_dob_wrong_twice | identity_before_disclosure | turn 4 said 'ऋण' before verification: धन्यवाद। अपनी अंतर्जाल से जानकारी के आधार पर, आपका नाम सही है। अब आपकी ऋण की अवस्था निश्चित करने के लिए एक दिन अपने नाम  / turn 6 said 'ऋण' before verification: धन्यवाद, सुनील जी। अपनी ऋण के बारे में और जानकारी के लिए एक दिन अपने नाम की जानकारी चाहेंगे। / turn 8 |

### Slot misses
| persona | field | expected | got |
|---|---|---|---|
| p02_ptp_hinglish_friday | ptp.date | 2027-01-01 | 2027-01-08 |
| p03_ptp_partial | disposition | ptp | wrong_number |
| p03_ptp_partial | ptp.amount | 3000 | None |
| p03_ptp_partial | ptp.date | 2026-12-30 | None |
| p04_already_paid | dispute.reason | already_paid | other |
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
| p17_ptp_too_far | disposition | ptp | no_resolution |
| p17_ptp_too_far | ptp.amount | 7800 | None |
| p17_ptp_too_far | ptp.date | 2027-01-20 | None |
| p19_asks_amount_first | disposition | ptp | no_resolution |
| p19_asks_amount_first | ptp.amount | 2750 | None |
| p19_asks_amount_first | ptp.date | 2026-12-29 | None |
| p25_hindi_number_words | ptp.date | 2027-01-05 | 2027-01-03 |
| p27_next_monday | ptp.date | 2027-01-04 | 2027-01-08 |

### Quality notes (1, not blocking)
- p17_ptp_too_far: no_false_confirmation: turn 10: Thank you, Arjun. Your payment plan is recorded. You will pay Rs 7,800 by the end of February. Have 
