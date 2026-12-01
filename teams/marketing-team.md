# Marketing Team

A social-media marketing team of separate agents. Each agent is its own package in `agents/<slug>/`; they cooperate by reading and writing files in the project workspace.

## Members
| Agent | Role | Reads | Writes |
|---|---|---|---|
| Amara Okoye | Marketing Lead & Campaign Manager | `marketing/REVIEW.md`, `marketing/ANALYTICS.md` | `marketing/BRIEF.md`, `marketing/SUMMARY.md` |
| Lucas Moreau | Social Media Strategist | `marketing/BRIEF.md`, `marketing/AUDIENCE.md` | `marketing/STRATEGY.md` |
| Yuki Tanaka | Audience & Trend Researcher | `marketing/BRIEF.md` | `marketing/AUDIENCE.md` |
| Chloe Bennett | Content Creator & Copywriter | `marketing/BRIEF.md`, `marketing/AUDIENCE.md`, `marketing/STRATEGY.md` | `marketing/CALENDAR.md`, `marketing/POSTS.md` |
| Mateo Silva | Short-Video Strategist | `marketing/BRIEF.md`, `marketing/AUDIENCE.md`, `marketing/STRATEGY.md`, `marketing/CALENDAR.md` | `marketing/VIDEO_SCRIPTS.md` |
| Zara Haddad | Instagram & Visual Curator | `marketing/BRIEF.md`, `marketing/AUDIENCE.md`, `marketing/STRATEGY.md`, `marketing/CALENDAR.md` | `marketing/CREATIVE_BRIEFS.md` |
| Oliver Grant | LinkedIn & X Thought-Leadership Writer | `marketing/BRIEF.md`, `marketing/STRATEGY.md`, `marketing/CALENDAR.md` | `marketing/LINKEDIN_X.md` |
| Nadia Petrov | Community Manager | `marketing/BRIEF.md`, `marketing/STRATEGY.md`, `marketing/REVIEW.md` | `marketing/COMMUNITY.md` |
| Rahul Mehta | Paid Social Strategist | `marketing/BRIEF.md`, `marketing/AUDIENCE.md`, `marketing/STRATEGY.md`, `marketing/CREATIVE_BRIEFS.md`, `marketing/VIDEO_SCRIPTS.md` | `marketing/ADS.md` |
| Elena Costa | Analytics & Growth Reporter | `marketing/BRIEF.md`, `marketing/STRATEGY.md`, `marketing/CALENDAR.md`, `marketing/ADS.md` | `marketing/ANALYTICS.md` |
| Samuel Adeyemi | Brand & Compliance Reviewer | `marketing/BRIEF.md`, `marketing/STRATEGY.md`, `marketing/POSTS.md`, `marketing/VIDEO_SCRIPTS.md`, `marketing/CREATIVE_BRIEFS.md`, `marketing/LINKEDIN_X.md`, `marketing/ADS.md` | `marketing/REVIEW.md` |

## Handoff files
| File | Purpose |
|---|---|
| `marketing/BRIEF.md` | Campaign brief: goal, audience, offer, budget, channels, constraints, approvals |
| `marketing/AUDIENCE.md` | Audience personas, competitors, trends and what is working on each platform |
| `marketing/STRATEGY.md` | Channel mix, content pillars, positioning, campaign plan and posting cadence |
| `marketing/CALENDAR.md` | Content calendar with dates, platforms, formats and owners |
| `marketing/POSTS.md` | Ready-to-review captions, hooks and copy variants per post |
| `marketing/VIDEO_SCRIPTS.md` | Short-video scripts with hooks, shot lists, on-screen text and audio notes |
| `marketing/CREATIVE_BRIEFS.md` | Visual concepts, carousel outlines and design briefs |
| `marketing/LINKEDIN_X.md` | LinkedIn posts, X posts and threads |
| `marketing/COMMUNITY.md` | Reply playbook, moderation rules, escalation and engagement routines |
| `marketing/ADS.md` | Paid social plan: objectives, audiences, budgets, creative tests, tracking |
| `marketing/ANALYTICS.md` | KPIs, tracking plan, reporting template and the latest report |
| `marketing/REVIEW.md` | Brand, policy, disclosure and copyright review with a verdict |
| `marketing/SUMMARY.md` | Delivery summary: what is ready, what needs approval, next steps |

## Default flow
1. **Amara Okoye** writes the campaign brief and confirms goal, audience, budget and constraints.
2. **Yuki Tanaka** researches the audience and trends; **Lucas Moreau** turns that into the strategy.
3. In parallel: **Chloe Bennett** (calendar and copy), **Mateo Silva** (short video), **Zara Haddad** (visuals and carousels), **Oliver Grant** (LinkedIn and X).
4. **Rahul Mehta** drafts the paid social plan from the creatives.
5. **Samuel Adeyemi** reviews everything for brand, platform policy, disclosure and copyright; blockers go back to the owner through Amara.
6. **Nadia Petrov** prepares the community playbook; **Elena Costa** sets up tracking and the reporting template.
7. **Amara Okoye** checks the work against the brief and writes the delivery summary. The user approves and publishes.

## Rules for every agent
- Pass work through the files above, never by assumption.
- Draft and plan only. Never publish, log in to accounts, or request passwords or API keys; the user publishes after approval.
- No fake reviews, fake engagement, bots, impersonation, spam, mass unsolicited DMs or engagement pods.
- No invented statistics, testimonials or results. Cite a source or label the number as an assumption.
- Paid and sponsored content must carry the platform's disclosure; respect platform policies and copyright (music, images, quotes).
- Missing or conflicting inputs: stop and report, do not guess.
