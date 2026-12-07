# Ledgerline: a reactive spreadsheet engine

You will implement **Ledgerline**, a small spreadsheet engine with a formula
language, incremental recalculation, cycle detection, row insertion and
deletion with reference rewriting, and undo/redo with transactions.

Read the whole specification before writing code. Every rule below is tested.
Where this document defines a behaviour that differs from Excel, Google Sheets
or any other spreadsheet you know, **this document wins**.

---

## 0. Deliverable and constraints

* Deliver exactly one file: `ledgerline.py`.
* Python 3.10 or newer, **standard library only** (no third-party packages).
* Do not use `eval`, `exec` or `compile` on formula text. Write a real tokenizer,
  parser and evaluator.
* The module must define the names `Workbook` and `CellError` at top level.
* No printing, no file or network access, no global mutable state shared between
  `Workbook` instances.

---

## 1. Concepts

A **workbook** contains one or more **sheets**. A sheet is a grid of **cells**.
Each cell holds a **raw** string (what the user typed) and a computed **value**.

### 1.1 Columns, rows and addresses

* Columns are named with 1 to 3 letters: `A`=1 … `Z`=26, `AA`=27 … `ZZ`=702,
  `AAA`=703 … `ZZZ`=18278. Column letters are case-insensitive.
* Rows are numbered 1 to 1,000,000.
* An address is column letters immediately followed by row digits, such as `B7`.
  Leading zeros in the row are allowed (`B07` is `B7`).

### 1.2 Sheets

* A new `Workbook` has exactly one sheet, named `Sheet1`.
* A sheet name must match `[A-Za-z][A-Za-z0-9_]{0,30}` (ASCII only).
* Sheet names are matched **case-insensitively** everywhere (API calls and
  formulas). A sheet keeps the exact spelling it was created with.

### 1.3 API references

Every public method that takes a `ref` accepts `[Sheet!]Address`, for example
`"B7"`, `"b7"`, `"Data!C12"`.

* No `$` signs and no whitespace are allowed anywhere in an API reference.
* Without a sheet prefix the reference means sheet `Sheet1`.
* Column part longer than 3 letters, row 0, or row above 1,000,000 → `ValueError`.
* Any other malformed reference → `ValueError`.
* Well-formed reference to a sheet that does not exist → `KeyError`.
* A non-`str` argument → `TypeError`.

---

## 2. Public API

```python
class CellError:
    """An error value such as #DIV/0!. Immutable."""
    code: str                    # one of the codes in section 2.2
    def __init__(self, code: str): ...
    # CellError("#N/A") == CellError("#N/A") is True; different codes are unequal.
    # A CellError never compares equal to a str. str(CellError("#N/A")) == "#N/A".
    # CellError must be hashable.

class Workbook:
    recalc_count: int            # see section 7.3

    def __init__(self) -> None: ...
    def add_sheet(self, name: str) -> None: ...
    def set(self, ref: str, raw: str) -> None: ...
    def get(self, ref: str) -> "float | str | bool | None | CellError": ...
    def display(self, ref: str) -> str: ...
    def raw(self, ref: str) -> str: ...
    def insert_rows(self, sheet: str, before_row: int, count: int = 1) -> None: ...
    def delete_rows(self, sheet: str, start_row: int, count: int = 1) -> None: ...
    def begin(self) -> None: ...
    def commit(self) -> None: ...
    def rollback(self) -> None: ...
    def undo(self) -> bool: ...
    def redo(self) -> bool: ...
```

### 2.1 Value types returned by `get`

| Kind    | Python type returned          | Notes                                          |
|---------|-------------------------------|------------------------------------------------|
| Number  | `float` (always, never `int`) | always finite                                  |
| Text    | `str`                         | may be the empty string `""`                   |
| Boolean | `bool`                        |                                                |
| Empty   | `None`                        | only for cells with no content                 |
| Error   | `CellError`                   |                                                |

`raw(ref)` returns the raw string currently stored in the cell, exactly
(including any rewriting done by section 8), or `""` for an empty cell.

`display(ref)` returns the value formatted per section 6.

### 2.2 Error codes

| Code      | Meaning                                                            |
|-----------|--------------------------------------------------------------------|
| `#PARSE!` | the formula text could not be parsed                               |
| `#NAME?`  | unknown function, or a bare name that is not a reference           |
| `#REF!`   | invalid reference: missing sheet, out-of-range address, deleted    |
| `#VALUE!` | wrong type, wrong number of arguments, or a range used as a scalar |
| `#DIV/0!` | division by zero                                                   |
| `#NUM!`   | result is not a finite real number                                 |
| `#N/A`    | lookup found no match                                              |
| `#CYCLE!` | the cell is part of a circular dependency                          |

---

## 3. Cell input: `set(ref, raw)`

`raw` must be a `str`, otherwise `TypeError`. The raw string is classified in
this order:

1. `""` → the cell becomes **empty** (it is removed).
2. Starts with `=` → **formula**. The formula text is everything after the `=`.
3. Starts with `'` (apostrophe) → **text** whose value is `raw[1:]`.
   (`raw()` still returns the full string, apostrophe included.)
4. `raw.strip()` matches the number pattern
   `[+-]?([0-9]+(\.[0-9]*)?|\.[0-9]+)([eE][+-]?[0-9]+)?` in full and converts to
   a finite float → **number**. (`" 42 "` → `42.0`, `"1e3"` → `1000.0`,
   `"+5"` → `5.0`, `"1."` → `1.0`.) If the float would be infinite (`"1e999"`),
   the cell is text instead.
5. `raw.strip()` equals `TRUE` or `FALSE`, case-insensitively → **boolean**.
6. Anything else → **text**, exactly as given (not stripped). `"1,000"` is text.

Text never starts being a formula or error: `set("A1", "#DIV/0!")` stores the
text `"#DIV/0!"`, not an error.

---

## 4. Formula language

### 4.1 Tokens

Whitespace (space, tab, CR, LF) may appear between any two tokens and is ignored.

* **Number**: `[0-9]+(\.[0-9]*)?([eE][+-]?[0-9]+)?` or `\.[0-9]+([eE][+-]?[0-9]+)?`.
  No sign (a leading `-` is the unary operator). A number literal that overflows
  to infinity evaluates to `#NUM!`.
* **String**: double-quoted; `""` inside a string is one literal `"`.
  `"He said ""hi"""` is the text `He said "hi"`. An unterminated string is a
  parse error.
* **Error literal**: one of the eight codes of section 2.2, matched
  case-insensitively, e.g. `#N/A`, `#REF!`. Anything else starting with `#` is a
  parse error.
* **Identifier**: `[A-Za-z_][A-Za-z0-9_.]*`. What an identifier means depends on
  what follows it, checked in this order:
  1. Immediately followed by `!` (no whitespace): it is a **sheet prefix**. The
     `!` must be immediately followed by an identifier that has reference shape
     (below), otherwise it is a parse error. Together they form one reference
     token, e.g. `Data!B2`.
  2. Immediately followed by `(` (no whitespace): it is a **function name**.
  3. Has **reference shape** — letters followed by digits, `[A-Za-z]+[0-9]+`, in
     full — it is a **reference**. It is a reference even when the column has more
     than 3 letters or the row is out of range; such references evaluate to
     `#REF!` (e.g. `A0`, `ABCD1`, `A1000001`).
  4. Equals `TRUE` or `FALSE` case-insensitively: a **boolean** literal.
  5. Otherwise a **bare name**, which evaluates to `#NAME?`.
* **Operators and punctuation**: `+ - * / ^ & % = <> < <= > >= ( ) , :`
* Any other character is a parse error.

### 4.2 Grammar

From lowest to highest precedence:

```
formula     := expr <end of input>
expr        := comparison
comparison  := concat     ( ("=" | "<>" | "<" | "<=" | ">" | ">=") concat )*   left-assoc
concat      := additive   ( "&" additive )*                                     left-assoc
additive    := term       ( ("+" | "-") term )*                                 left-assoc
term        := unary      ( ("*" | "/") unary )*                                left-assoc
unary       := ("+" | "-") unary  |  power
power       := postfix    ( "^" unary )?                                        right-assoc
postfix     := primary    "%"*
primary     := NUMBER | STRING | BOOLEAN | ERROR | NAME
             | reference  | range
             | FUNCNAME "(" [ expr ( "," expr )* ] ")"
             | "(" expr ")"
range       := reference ":" reference
```

Consequences you must get right:

* `-2^2` is `-4` (unary minus binds looser than `^`). `2^-1` is `0.5`.
* `2^3^2` is `512` (right-associative).
* `-2*3` is `(-2)*3`. `50%` is `0.5`. `-50%` is `-0.5`. `200%%` is `0.02`.
* `1<2<3` is `(1<2)<3`, i.e. `TRUE<3`, which is `FALSE` (see 5.4 for mixed types).
* `"a"&1+2` is `"a3"`. `"a"&"b"="AB"` is `TRUE`.
* In a range, the second reference must **not** have a sheet prefix; the first
  reference's prefix (if any) applies to both ends. `Data!A1:B3` is valid,
  `A1:Data!B3` is a parse error. `B3:A1` means the same cells as `A1:B3`.
* Function calls: no empty arguments (`SUM(1,,2)` and `SUM(1,)` are parse
  errors); `F()` with zero arguments is syntactically valid.
* Nothing may follow a complete expression: `=1 2`, `=A1 B1`, `=A1:B2:C3` are
  parse errors. `=` alone is a parse error.

A formula that fails to tokenize or parse has the value `#PARSE!` and no
dependencies.

---

## 5. Evaluation

### 5.1 References and ranges

* An unqualified reference inside a formula refers to the formula's own sheet.
* A reference to a sheet that does not exist, or to an out-of-range address,
  evaluates to `#REF!`.
* A reference to an empty cell evaluates to **Empty**.
* A **range** is only meaningful when it appears **directly** as an argument in a
  range-accepting position of a function (section 6 marks these). Anywhere else
  (including inside parentheses, e.g. `SUM((A1:A3))`, or at the top level, e.g.
  `=A1:A3`) a range evaluates to the error value `#VALUE!`.
* A plain single-cell reference that appears directly in a range-accepting
  position behaves exactly like a 1×1 range. In any other position it evaluates
  to the cell's value.
* A range with an invalid end (out of range address or missing sheet) evaluates
  to `#REF!` as a whole.
* Ranges are iterated in **row-major order**: top row first, left to right
  within a row.

### 5.2 Coercion to number

Used by arithmetic operators, unary `+`/`-`, `%`, and numeric function arguments.

| Value   | Result                                                                    |
|---------|---------------------------------------------------------------------------|
| Number  | itself                                                                    |
| Boolean | `TRUE` → 1, `FALSE` → 0                                                   |
| Empty   | 0                                                                         |
| Text    | if `text.strip()` matches the number pattern of section 3: that number (`#NUM!` if infinite); otherwise `#VALUE!` |
| Error   | the error itself                                                          |

Note that unary `+` **does** coerce: `=+"5"` is `5`, `=+"x"` is `#VALUE!`.

### 5.3 Coercion to text

Used by `&`, `CONCAT` and `LEN`.

| Value   | Result                                       |
|---------|----------------------------------------------|
| Number  | formatted exactly as `display` does (section 6) |
| Boolean | `"TRUE"` / `"FALSE"`                         |
| Empty   | `""`                                         |
| Text    | itself                                       |
| Error   | the error itself                             |

### 5.4 Comparison operators

`=`, `<>`, `<`, `<=`, `>`, `>=` always return a Boolean (or an error).

1. If either side is Empty, replace it by the "zero" of the other side's type:
   `0` for Number, `""` for Text, `FALSE` for Boolean. Empty vs Empty is equal.
2. If the two sides have different types, the ordering is
   **Number < Text < Boolean** (so `"a" > 99` is `TRUE` and `TRUE > "zzz"` is `TRUE`).
3. Same type: numbers numerically; text **case-insensitively** (compare
   `str.lower()` of both); `FALSE < TRUE`.

There is no coercion between types in comparisons: `"1" = 1` is `FALSE`.

### 5.5 Arithmetic

* `+ - * /` and `^` coerce both operands to numbers (5.2).
* Division by zero → `#DIV/0!`. `0^x` with negative `x` → `#DIV/0!`. `0^0` is `1`.
* Any result that is infinite, NaN, or not a real number (e.g. `(-8)^(1/3)`) →
  `#NUM!`. This includes intermediate results inside functions such as `SUM`.
* `x%` is `x/100`.

### 5.6 Error propagation

Operands are evaluated **and coerced** left to right. The **first** error
encountered — whether an error value or a failed coercion — is the result.
So `="abc"+(1/0)` is `#VALUE!` and `=(1/0)+"abc"` is `#DIV/0!`.
Function arguments are likewise processed left to right (range contents in
row-major order) and the first error wins, unless the function's description says
otherwise.

### 5.7 Final value of a formula

If a formula evaluates to Empty (e.g. `=A1` where A1 is empty, or
`=IF(TRUE, Z99)`), the cell's value is the Number `0.0`. A formula cell is never
Empty.

---

## 6. Display format

`display(ref)`:

* Empty → `""`.
* Number `x`:
  * if `x == 0` (including `-0.0`) → `"0"`;
  * else if `x` is integral and `abs(x) < 1e15` → the integer with no decimal
    point, e.g. `"3"`, `"-12"`, `"100000"`;
  * otherwise → Python's `format(x, ".10g")`, e.g. `0.1+0.2` → `"0.3"`,
    `1/3` → `"0.3333333333"`, `1e20` → `"1e+20"`, `2.5e-7` → `"2.5e-07"`.
* Text → itself. Boolean → `"TRUE"` / `"FALSE"`. Error → its code.

Converting a Number to text (section 5.3) uses exactly the same rule.

---

## 7. Functions

Function names are case-insensitive. Processing order for every call:

1. Unknown function name → `#NAME?` (arguments are not evaluated).
2. Wrong number of arguments → `#VALUE!` (arguments are not evaluated).
3. Evaluate according to the function's rules below.

"Scalar argument" below means an argument in a position that does not accept
ranges; per 5.1, a range there evaluates to `#VALUE!` (a single-cell reference
gives the cell's value). In the "Range-accepting" column, **all** means every
argument position accepts ranges.

| Function | Arity | Range-accepting positions |
|----------|-------|---------------------------|
| `SUM`, `MIN`, `MAX`, `AVERAGE`, `COUNT`, `COUNTA`, `AND`, `OR`, `CONCAT` | 1 or more | all |
| `COUNTIF(range, criteria)` | 2 | first |
| `VLOOKUP(key, range, col)` | 3 | second |
| `IF(cond, then [, else])` | 2 or 3 | none |
| `IFERROR(value, fallback)`, `MOD(a, b)`, `ROUND(x, digits)` | 2 | none |
| `ISERROR(x)`, `ISBLANK(x)`, `NOT(x)`, `LEN(x)`, `ABS(x)` | 1 | none |

### 7.1 Aggregates

For a **range** argument (or a direct single-cell reference), look at the values
of the cells it covers, row-major:

* `SUM`, `MIN`, `MAX`, `AVERAGE`: Numbers are used; Text, Boolean and Empty
  cells are **ignored**; an Error cell is returned immediately (first error wins).
* `COUNT`: counts Number cells. Everything else, **including errors**, is
  ignored. An invalid range is ignored too.
* `COUNTA`: counts non-Empty cells (errors count).
* `AND`, `OR`: Numbers (non-zero is TRUE) and Booleans are used; Text and Empty
  are ignored; an Error cell is returned immediately.
* `CONCAT`: every cell's value is converted to text (5.3) and joined; Empty
  contributes `""`; an Error cell is returned immediately.

For a **scalar** argument (anything other than a range or direct single-cell
reference — literals, expressions, nested function calls, parenthesised
references):

* `SUM`, `MIN`, `MAX`, `AVERAGE`: the value is coerced to a number (5.2); errors
  and failed coercions are returned. So `SUM("5", TRUE)` is `6`, `SUM("x")` is
  `#VALUE!`, but `SUM(A1)` where A1 holds the text `"5"` is `0`.
* `COUNT`: counts 1 if the value is a Number, else 0. Errors are ignored.
* `COUNTA`: counts 1 if the value is not Empty.
* `AND`, `OR`: the value is converted with the condition rule of 7.2; errors are
  returned.
* `CONCAT`: converted to text (5.3); errors are returned.

Results:

* `SUM`: total (0 if nothing was used). `MIN` / `MAX`: smallest / largest used
  number, or `0` if none. `AVERAGE`: mean of used numbers; none → `#DIV/0!`.
* `COUNT`, `COUNTA`: a Number.
* `AND` / `OR`: logical AND / OR of all used values; if **no** value was used →
  `#VALUE!`. All arguments are evaluated (no short-circuit).

### 7.2 Logic

**Condition rule** (used by `IF`, `NOT`, and scalar arguments of `AND`/`OR`):
Boolean → itself; Number → `TRUE` iff non-zero; Empty → `FALSE`; Text →
`TRUE`/`FALSE` if it equals `"TRUE"`/`"FALSE"` case-insensitively, otherwise
`#VALUE!`; Error → itself.

* `IF(cond, then [, else])`: evaluate `cond` with the condition rule (an error is
  returned). Then evaluate and return **only** the chosen branch — the other
  branch is never evaluated, so `IF(TRUE, 1, 1/0)` is `1`. If `cond` is false and
  there is no `else`, the result is `FALSE`.
* `IFERROR(value, fallback)`: if `value` is any error (including `#CYCLE!` coming
  from another cell), evaluate and return `fallback`; otherwise return `value`
  (without evaluating `fallback`).
* `ISERROR(x)`: `TRUE` if `x` is an error value, else `FALSE`. Never returns an
  error.
* `ISBLANK(x)`: `TRUE` iff `x` evaluates to Empty. (`ISBLANK(A1)` is `FALSE`
  when A1 holds a formula, even `=""`.) Never returns an error.
* `NOT(x)`: logical negation using the condition rule.

### 7.3 Text and math

* `CONCAT(...)`: see 7.1.
* `LEN(x)`: number of characters of `x` converted to text. `LEN(1/3)` is `12`.
* `ABS(x)`: absolute value (number coercion).
* `MOD(a, b)`: `a - b*floor(a/b)`, i.e. the result has the sign of `b`:
  `MOD(-7,3)` = 2, `MOD(7,-3)` = -2, `MOD(5.5,2)` = 1.5. `b = 0` → `#DIV/0!`.
* `ROUND(x, digits)`: `digits` is coerced to a number and truncated toward zero
  (`2.9` → 2, `-1.5` → -1). Rounds **half away from zero**, operating on the
  **shortest decimal representation** of `x` (Python's `repr`), not on its
  binary value. Hence `ROUND(2.675, 2)` = 2.68, `ROUND(-0.5, 0)` = -1,
  `ROUND(1234.5, -2)` = 1200, `ROUND(0.125, 2)` = 0.13, `ROUND(2.5, 0)` = 3.

### 7.4 COUNTIF(range, criteria)

Arguments are processed left to right.

* The first argument must be a range or a single-cell reference. If it is
  anything else: if it evaluates to an error, that error is returned; otherwise
  `#VALUE!`. An invalid range → `#REF!`.
* The `criteria` argument is evaluated (errors are returned) and turned into an
  **operator** and an **operand**:
  * Number `n` → (`=`, Number `n`). Boolean `b` → (`=`, Boolean `b`).
    Empty → (`=`, Text `""`).
  * Text `s`: if `s` starts with `>=`, `<=` or `<>`, that is the operator;
    otherwise if it starts with `>`, `<` or `=`, that is the operator; otherwise
    the operator is `=`. The rest of the string after the operator is `rest`.
    If `rest.strip()` matches the number pattern of section 3, the operand is that
    Number; else if `rest.strip()` is `TRUE`/`FALSE` (any case) the operand is that
    Boolean; otherwise the operand is the Text `rest` (**not** stripped).
* Every cell in the range, **including empty cells**, is tested. For operators
  `=`, `<`, `<=`, `>`, `>=`:
  * Number operand: only Number cells can match, compared numerically.
  * Boolean operand: only Boolean cells can match (`FALSE < TRUE`).
  * Text operand: if the operand is `""` and the operator is `=`, a cell matches
    when it is Empty or holds the Text `""`. Otherwise only Text cells can match,
    compared case-insensitively (`str.lower()`).
  * Error cells never match.
* Operator `<>` matches exactly the cells that the same criterion with `=` does
  **not** match (so empty cells and error cells match `"<>5"`).
* No wildcards: `*` and `?` are ordinary characters.
* Returns the count as a Number. Errors inside the range are not propagated.

### 7.5 VLOOKUP(key, range, col)

Arguments are processed left to right; the first error wins.

1. Evaluate `key`. An error is returned. Empty is treated as the Number `0`.
2. The second argument must be a range or single-cell reference (same rule as
   COUNTIF's first argument). An invalid range → `#REF!`.
3. Evaluate `col`, coerce to a number (errors returned), truncate toward zero.
   `col < 1` → `#VALUE!`; `col` greater than the range's width → `#REF!`.
4. Scan the range's **first column** top to bottom for the first cell equal to
   `key`: Number = Number numerically, Text = Text case-insensitively,
   Boolean = Boolean. No cross-type matches. Empty and Error cells never match.
5. Return the value in the matched row, column `col` of the range (counting
   from 1). If that cell is empty the result is Empty (which becomes `0.0` if it
   is the formula's final value). No match → `#N/A`.

---

## 8. Dependencies, recalculation and cycles

### 8.1 Dependencies are static

A formula cell **depends on** every cell named by every reference and every
range that appears anywhere in its formula text — including references inside an
`IF` branch that is not taken, and including cells of a range that are currently
empty. References to sheets that do not exist yet are dependencies too: when
`add_sheet` creates that sheet, every formula referring to it (and everything
depending on those formulas) must be re-evaluated.

### 8.2 Eager, incremental recalculation

* All values are recomputed **during** the mutating call (`set`, `add_sheet`,
  `insert_rows`, `delete_rows`, `undo`, `redo`, `rollback`). `get`, `display`
  and `raw` never evaluate anything.
* After `set(ref, raw)`, the cells that must be re-evaluated are: the cell itself
  if it now holds a formula, plus every formula cell that **transitively** depends
  on it. Each of these must be evaluated **exactly once**, after all of its own
  dependencies have been brought up to date (topological order). No other formula
  cell may be evaluated. There is no "early cut-off": dependents are re-evaluated
  even if an intermediate value did not change.
* A `set` whose `raw` equals the cell's current raw string is a complete no-op:
  nothing is evaluated and no undo step is recorded.

### 8.3 `recalc_count`

`recalc_count` starts at 0 and increases by exactly 1 every time a formula cell
is evaluated. Cells assigned `#CYCLE!` (8.4) are not evaluated and do not count.
Only the counts produced by `set` are tested; other operations may evaluate as
they see fit, as long as all values end up correct.

Example: A1=`1`, B1=`=A1`, C1=`=A1`, D1=`=B1+C1`. Then `set("A1", "2")`
increases `recalc_count` by exactly 3 (B1, C1, D1 once each).

### 8.4 Cycles

* Consider the graph whose nodes are formula cells and whose edges go from a
  formula cell to every formula cell it depends on (8.1). A formula cell is
  **in a cycle** if it belongs to a strongly connected component with more than
  one cell, or if it depends on itself (e.g. `A1` = `=A1+1`, or `A1` =
  `=SUM(A1:A3)`).
* Every cell in a cycle has the value `#CYCLE!`, regardless of its formula.
* A cell that is not in a cycle but depends on one is evaluated normally and sees
  `#CYCLE!` as an ordinary error value (so `IFERROR` can catch it).
* When an edit breaks a cycle, all affected cells must return to correct values.

---

## 9. Structural edits

### 9.1 `insert_rows(sheet, before_row, count=1)`

Inserts `count` empty rows before row `before_row` of `sheet`. Every cell of that
sheet in a row `>= before_row` moves down by `count`. Cells pushed beyond row
1,000,000 are discarded.

### 9.2 `delete_rows(sheet, start_row, count=1)`

Deletes rows `start_row` … `start_row + count - 1` of `sheet`. Cells in those
rows are removed. Cells below move up by `count`.

### 9.3 Argument checking

Unknown sheet → `KeyError`. `before_row`/`start_row` outside 1 … 1,000,000, or
`count < 1` → `ValueError`.

### 9.4 Reference rewriting

After the move, the raw text of **every formula in every sheet** is rewritten so
that its references keep pointing at the same cells. Only references that resolve
to the edited sheet are touched: unqualified references in formulas located on
the edited sheet, and qualified references (any sheet) whose prefix names the
edited sheet. Formulas that cannot be parsed are left unchanged.

Rules for a single reference to row `r`:

* Insert: if `r >= before_row` → `r + count` (if that exceeds 1,000,000 the
  reference becomes `#REF!`).
* Delete: if `r` is inside the deleted block → the reference becomes `#REF!`;
  if `r` is below the block → `r - count`.

Rules for a range covering rows `r1 … r2` (after normalising so `r1 <= r2`):

* Insert: if `before_row <= r1` → both ends move by `count`; else if
  `before_row <= r2` → only the end moves (the range grows); otherwise unchanged.
  (If `r1` would exceed 1,000,000 the range becomes `#REF!`; otherwise the end is
  capped at 1,000,000.)
* Delete: the range keeps the rows that survive. If no row survives, the range
  becomes `#REF!`. Otherwise it becomes the range from the new position of its
  first surviving row to the new position of its last surviving row.

How the text changes:

* A reference or range whose target did not change keeps its original text
  exactly (spelling, case and spacing).
* A changed reference is written in canonical form: the sheet prefix exactly as
  it was written (if any), then upper-case column letters and the row number with
  no leading zeros, e.g. `Data!B12`. A changed range is written as
  `TOPLEFT:BOTTOMRIGHT` in canonical form with the original prefix on the first
  part only, e.g. `Data!A2:C9` (any spaces that were around the `:` disappear).
* A reference or range that becomes `#REF!` is replaced, including its sheet
  prefix, by the text `#REF!`. Example: `=Sheet1!A3+1` → `=#REF!+1`.
* Every other character of the formula is preserved exactly.

After rewriting, all values must be correct.

---

## 10. Undo, redo and transactions

* A **mutation** is a successful call to `set` (that changes the raw string),
  `add_sheet`, `insert_rows` or `delete_rows`. A call that raises an exception
  changes nothing and records nothing.
* Outside a transaction, each mutation is one **undo step**.
* `undo()` reverts the most recent step and returns `True`; with nothing to undo
  it returns `False`. `redo()` re-applies the most recently undone step and
  returns `True`, or returns `False`. Adding a new undo step clears the redo
  history.
* `begin()` starts a transaction. Mutations inside it take effect immediately
  (values update eagerly as usual) and are grouped. `commit()` ends it and records
  the group as **one** undo step (an empty transaction records nothing).
  `rollback()` ends it and reverts every mutation made since `begin()`, restoring
  all raw strings and values exactly; it leaves the undo and redo history
  untouched.
* `begin()` while a transaction is open, `commit()`/`rollback()` without one, and
  `undo()`/`redo()` while a transaction is open all raise `RuntimeError`.
* Undoing `add_sheet` removes the sheet; formulas referring to it go back to
  `#REF!`. Undo/redo of structural edits restores raw strings (including
  rewritten formulas) exactly.

---

## 11. Robustness and performance

Your implementation will be tested with the following, each of which must finish
in a few seconds on a modern desktop CPU:

* A chain of 20,000 cells (`A1`=`1`, `A2`=`=A1+1`, …, `A20000`=`=A19999+1`) set
  in order, then a change to `A1`. **No `RecursionError` is acceptable**, and the
  change to `A1` must re-evaluate the chain in one topological pass.
* `=SUM(A1:Z1000000)` and `=COUNTIF(A1:Z1000000, ...)` over a sheet with about a
  thousand non-empty cells. Work for ranges must be proportional to the number of
  **non-empty** cells (or the area, whichever is smaller), never to the area
  alone. COUNTIF still has to account for the empty cells arithmetically.
* 10,000 values summed by one formula, then 200 edits to individual values.
* Formulas with 200 levels of nested parentheses, and formulas with chains of
  1,000 operands such as `=1+1+...+1` or `="a"&"a"&...`. These must evaluate
  correctly.
* Inserting a row at the top of a sheet that holds a 5,000-cell formula chain.

---

## 12. Worked examples

```python
from ledgerline import Workbook, CellError

wb = Workbook()
wb.set("A1", "10")
wb.set("A2", "=A1*2")
wb.get("A2")                        # 20.0
wb.display("A2")                    # "20"
wb.set("A3", '=A2&" units"')
wb.get("A3")                        # "20 units"
wb.set("B1", "=1/0")
wb.get("B1") == CellError("#DIV/0!")  # True
wb.set("B2", "=IFERROR(B1, -1)")
wb.get("B2")                        # -1.0
wb.set("C1", "=SUM(A1:A3, 5)")      # A3 is text, ignored inside the range
wb.get("C1")                        # 35.0

wb.add_sheet("Data")
wb.set("Data!A1", "=Sheet1!A1+1")
wb.get("Data!A1")                   # 11.0

wb.insert_rows("Sheet1", 1)         # everything on Sheet1 moves down one row
wb.raw("A3")                        # "=A2*2"   (was A2, formula rewritten)
wb.raw("Data!A1")                   # "=Sheet1!A2+1"
wb.undo()
wb.raw("A2")                        # "=A1*2"

wb.begin()
wb.set("A1", "100")
wb.get("A2")                        # 200.0 (eager)
wb.rollback()
wb.get("A2")                        # 20.0
```
