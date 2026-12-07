# Hull volume is not reported (issue #66)

`OutputPolytope.volume` is computed, but it is not a result to present. Reasons, from
`docs/research/belief-direction-count.md`:

- It depends on the direction count used by the support search (`directions`, `hull_directions`).
  The value rises as the count rises, and has not converged at 1000.
- It depends on the seed and on rare tail vertices (for example `tv_share` near WACC = growth).
- Its units mix $/share, a percentage and a multiple, so the raw number has no economic meaning.

Output bounds per output (`bounds()`, `support`) are the stable quantities. Use them. If a volume is
ever shown, fix the direction count at 300, use seeds 0 to 4, and show the spread.
