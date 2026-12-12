# What's being built on my block?

Type a Seattle address and get a plain-English, cited card of what is
being built there: the permits on file, what stage the project is at, and
any real public comment or appeal deadlines, with a source on every claim.

Built at the Seattle Claude Community x Tavily Build Day on Dec 12, 2026,
for the **City Hall Decoded** track: helping residents deal with local
government.

## How it works

- **Seattle Open Data (Socrata)** is the ground truth for permit records:
  Building Permits (`76t5-zqzr`) and Land Use Permits (`ht3q-kdvx`).
- **Tavily** finds what the datasets do not carry: public notices,
  comment and appeal windows, meetings, and local context around a
  project.
- **Claude** turns permit jargon into a readable timeline card. Deadlines
  are only shown when a cited source states them, and they are validated
  in code against that source. No source, no deadline.

## Setup

```bash
cp .env.example .env   # then add your Claude and Tavily API keys
```

Demo code lands here during Build Day. Submissions are due 1:00 PM PT,
Dec 12, 2026.
