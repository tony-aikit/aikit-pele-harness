You are working in `{workdir}`. This is a small, self-contained structural check.

A simply supported steel beam carries a uniform load and two point loads. Its
span, loads and section properties are in `data/beam.json` (SI units noted in
the keys; the uniform load already includes self weight).

Compute, using code (not by hand):

1. The two support reactions (kN).
2. The maximum bending moment (kN*m) and the position where it occurs (m from the left support).
3. The maximum vertical deflection (mm), using the elastic modulus and second moment of area in the file.
4. Whether that deflection meets the serviceability limit span/360.

Write the numbers to `output/results.json` with exactly these keys:
`reaction_left_kN`, `reaction_right_kN`, `max_moment_kNm`, `max_moment_position_m`,
`max_deflection_mm`, `deflection_ok` (true or false).

Also write `output/report.md`: a short memo with the method, a table of the results and a
one-sentence conclusion on the deflection check.
