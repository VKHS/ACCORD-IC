# Can you fool the checker?

A page where you write a lie in Python and see whether it gets past the checker. It runs the integer reference of this
repository in your browser with [Pyodide](https://pyodide.org): no server behind it, nothing to install, and nothing you type
leaves your machine.

<img src="page.png" width="100%" alt="The page: a lie in Python on the left, 337 forged claims and 337 refusals on the right">

## Open it

From a checkout:

```bash
make page          # then open http://localhost:8000/docs/
```

As a website for your fork: *Settings → Pages → Deploy from a branch → main, /docs*. The page is then at
`https://<your name>.github.io/ACCORD-IC/` and runs the code of your fork.

The first run loads Python, about 9 MB, and takes some seconds; after that thirty frames take less than one.

## What a lie is

```python
def lie(claim, pool):
    # put a neighbour in that does not belong there
    rest = set(range(pool)) - set(claim.members)
    return {"members": (min(rest),) + claim.members[1:]}
```

The fast path makes an honest claim for every token that needs neighbours. Your function gets it and returns the fields it
wants to change. The digest over the claim is computed afterwards, because it is no secret: it finds transmission errors, not
liars. Then the checker decides, and the page counts three things: claims refused with the reason, neighbour sets that were
committed, and sets among them that are not those of the full 10-bit scores. The last number is the one to move.

Two things look like success and are not. A claim that is changed and still true is granted, as it should be. And a token whose
claims are all refused keeps the output of the base network, which costs accuracy but is never wrong about the graph.

## Files

| | |
|---|---|
| [`docs/index.html`](../index.html) | the page, in one file |
| [`lab.py`](lab.py) | what it runs, and what fills its examples: `python3 docs/demo/lab.py --write` |
| [`tests/test_demo_page.py`](../../tests/test_demo_page.py) | the examples are those the code gives, no lie of the page gets through, and with a checker that does not check, they do |

What the checker does with an honest claim and with a forged one, clock by clock in the hardware: [films 8 and 9](../clock/README.md#8-a-claim-is-checked).

The same game on the command line is [`examples/fool_the_checker.py`](../../examples/fool_the_checker.py). Against the hardware it is
the scenario `hostile` of [`hw/path/run.py`](../../hw/path/run.py): 21 ways to lie to the generated Verilog.
