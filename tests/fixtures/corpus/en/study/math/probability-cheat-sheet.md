# Probability cheat sheet

## Conditional probability

P(A | B) = P(A and B) / P(B). It reads: the probability of A when we already know that B happened. Two events are independent if P(A | B) = P(A).

## Bayes' theorem

P(A | B) = P(B | A) * P(A) / P(B)

### Medical test example

A disease has a prevalence of 1 percent. A test has a sensitivity of 95 percent (it finds 95 percent of sick people) and a false positive rate of 5 percent.

Out of 10,000 people, 100 are sick and 95 of them test positive. Of the 9,900 healthy people, 5 percent, which is 495, also test positive. So 95 out of 590 positive results are real:

P(sick | positive) = 95 / 590, about 16 percent.

Even with a good test, most positive results are false when the disease is rare.

## Expectation and variance

- E[X] is the long-run average: the sum of each value times its probability.
- Var(X) = E[X^2] - (E[X])^2. The standard deviation is its square root.
- For independent variables, variances add up.

## Two key distributions

- **Binomial**: the number of successes in n independent tries with success probability p. Mean n*p, variance n*p*(1-p).
- **Normal**: the bell curve with mean mu and standard deviation sigma. About 68 percent of values lie within one sigma, 95 percent within two.

## Law of large numbers

The average of many independent trials gets closer to the expected value as the number of trials grows. It does not mean that a coin "owes" you a head after a run of tails.
