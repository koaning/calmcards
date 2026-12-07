---
title: Formatting your cards
blurb: Markdown basics for the front and back of a card.
---

# Formatting your cards

Cards support Markdown, LaTeX math, syntax-highlighted code blocks, and custom HTML widgets. Write the front and back of each card using any combination of these.

## Markdown basics

### Text

```markdown card
## Headings

**Bold**, *italic*, `inline code`, and [links](https://example.com).
```

### Lists and quotes

```markdown card
- Bullet lists
- with a few items

1. Numbered lists
2. count for you

> Blockquotes set a passage apart.
```

Standard Markdown works on both the front and back of a card. Cards are rendered with a sane sanitizer, so script tags are stripped — but a wide variety of HTML and Tailwind classes pass through.

## Where to go next

- [Widgets: terminal & code](/docs/widgets) for richer card content.
- [Math (KaTeX)](/docs/math) for equations.
- [HTML and Tailwind](/docs/custom-html) for fully custom layouts.
