# Third-party notices

## The `grilling` skill by Matt Pocock

Mifal's "Grill me" (`server/src/mifal/grill.py` and the built-in `grill-me` skill in
`server/src/mifal/seeds/skills/grill-me/`) adapts the method and the wording of the rules of the `grilling` skill:

- the **design tree** (every decision branches into the decisions that hang off it),
- the **frontier** (every decision whose prerequisites are settled) asked in **rounds**,
- **facts versus decisions** (look facts up, ask only decisions),
- a **recommended answer** for every question, worded so that accepting it is the natural "yes".

Source: https://github.com/mattpocock/skills, `skills/productivity/grilling/SKILL.md` at commit `1fffdf0c54d9`.

The runner-up answer, the two depths and the server-side caps are mifal's own.

The upstream license (MIT):

```
MIT License

Copyright (c) 2026 Matt Pocock

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```
