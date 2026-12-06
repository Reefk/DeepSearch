# SQL window functions

A window function computes a value for every row using a set of related rows, without collapsing them like GROUP BY does. The set is defined by `OVER (...)`.

## Example table

```sql
-- sales(region, month, amount)
```

## Ranking

- `ROW_NUMBER()` gives every row a unique number: 1, 2, 3, 4.
- `RANK()` gives equal values the same rank and then skips numbers: 1, 2, 2, 4.
- `DENSE_RANK()` gives equal values the same rank without gaps: 1, 2, 2, 3.

```sql
SELECT region, month, amount,
       RANK() OVER (PARTITION BY region ORDER BY amount DESC) AS rnk
FROM sales;
```

`PARTITION BY` restarts the calculation for each region.

## Running totals

```sql
SELECT month, amount,
       SUM(amount) OVER (ORDER BY month) AS running_total
FROM sales
WHERE region = 'North';
```

## LAG and LEAD

`LAG(amount)` reads the previous row and `LEAD(amount)` reads the next row. They are the easiest way to get month-over-month change:

```sql
SELECT month, amount,
       amount - LAG(amount) OVER (ORDER BY month) AS change
FROM sales
WHERE region = 'North';
```

The first row has no previous month, so its change is NULL.

## Mistakes to avoid

- Window functions run after WHERE, so you cannot filter on them directly. Put the query in a subquery or a CTE first.
- Without `ORDER BY` inside `OVER`, the "running" total is the same for all rows.
