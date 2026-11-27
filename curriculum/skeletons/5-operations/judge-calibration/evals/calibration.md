# Judge calibration

Stage 5, task "Calibrate the judge against your own labels" (lesson 5, §4). A judge
nobody has checked is an opinion with a number attached. Label a sample of one run's
outputs yourself (`evals/golden/labels.yaml`: faithful yes or no, correct yes or no, a
note), then measure how often the judge agrees with you.

## Method

1. Run the suite; pick the run.
2. Label every item in it from the passages and the reference, not from what you know.
3. Compute, per dimension: agreement (share of items you and the judge agree on),
   Cohen's kappa (agreement discounted for chance), bias (the judge's positive rate
   minus yours: positive is lenient).
4. Read every disagreement with the judge's reason. Fix by tightening the rubric or
   correcting the reference, never by moving the pass cut until the numbers look right.

## Results

| Run | Judge model | Items | Dimension | Agreement | Kappa | Bias |
|---|---|---|---|---|---|---|
| | | | faithfulness | | | |
| | | | correctness | | | |

## Disagreements and what they taught

One bullet per disagreement: item, your label, the judge's score and reason, what
changed because of it.

## Drift

Recalibrate when the judging model changes, and once a month otherwise; record each
calibration above so a drift shows as a trend.
