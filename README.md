# Tower Site Assistant

An AI assistant for telecom field engineers. Give it a site, a photo of an equipment panel and a question. It reads the photo, finds the approved guidance, checks that site's incident history, and answers with a source for each claim.

Built for the JazzWorld AI Associate Program, Module 8. All equipment, sites and incidents are fictional.

**Live app: https://towersiteworkshop.streamlit.app** | [Setup and links](SETUP.md)

![An investigation of warning A-17 with its sources](docs/investigation.png)

## Architecture

```mermaid
flowchart TD
    U[Engineer: question, site, photo] --> W[Streamlit app]
    W --> G1{Emergency?}
    G1 -- yes --> E[Fixed SOP-03 safety answer]
    G1 -- no --> A[LangChain agent + Gemini<br/>max 8 model calls, 10 tool calls]
    A <--> K[search_knowledge]
    A <--> V[analyze_panel_image]
    A <--> D[find_reference_diagram]
    A <--> S[lookup_site]
    A <--> I[lookup_incidents]
    K --> R[Query transformation, model/code filter,<br/>BM25 + dense, cross-encoder reranking]
    R --> KB[(27 manual, guide and SOP sections)]
    V --> IMG[(Panel photos, diagrams, uploads)]
    D --> IMG
    S --> CSV[(Site register)]
    I --> INC[(Incident history)]
    A --> G2{Answer check}
    G2 -- problems, once --> A
    G2 -- passes --> W
    G2 -- fails twice --> F[Answer withheld, evidence shown]
```

| Path | Contents |
|---|---|
| `app/retrieval.py` | Chunking, basic and advanced retrieval |
| `app/vision.py` | Panel reading with Gemini vision |
| `app/tools.py` | Five read-only tools and the evidence record |
| `app/guardrails.py` | Emergency rule and answer checks |
| `app/agent.py` | Agent, prompt, limits, model fallback |
| `streamlit_app.py` | Streamlit interface (the deployed app) |
| `app/main.py`, `static/` | Alternative HTML interface and API |
| `evaluation/` | Test cases, results, full tool traces in `runs/` |

## Design decisions

- **One chunk per section.** Sections average about 65 words, so splitting them would only lose context. Each chunk keeps its section ID, source file, revision and a unique chunk ID.
- **Identifiers are matched exactly.** A-17 means temperature on the NS-200 and humidity on the NS-220, and looks like A-71. Codes stay whole as search terms, and sections about other models are filtered out.
- **The agent cannot assume a model or code.** In testing, the agent guessed a model before the site lookup returned, and once guessed a code after a photo failed to load. Now a model is used as a filter only if the question, register or photo established it. Answers built on a code that nobody reported are rejected.
- **Checks run in code, not only in the prompt.** Before an answer is shown, the app checks that:
  - every cited ID was actually retrieved
  - every line explaining a code cites a manual section
  - no unsafe instruction or claimed action appears
  - a register/photo conflict is flagged
- **Emergencies skip the model.** Smoke, fire, arcing or a burning smell gives the fixed SOP-03 answer immediately.
- **Uploads stay in memory.** They are validated, re-encoded and never written to disk.

## Results

### Basic vs advanced retrieval

Basic is dense search alone. Both systems get the same question, chunks and k. Advanced also gets the site's registered model, as the agent does at runtime.

| Questions | k | System | Precision | Recall | MRR |
|---|---|---|---|---|---|
| Acceptance (7) | 3 | Basic | 0.333 | 0.643 | 0.667 |
| | 3 | **Advanced** | **0.524** | **0.881** | **0.905** |
| | 5 | Basic | 0.229 | 0.714 | 0.667 |
| | 5 | **Advanced** | **0.343** | **0.929** | **0.905** |
| Unseen (4) | 3 | Basic | 0.250 | 0.250 | 0.333 |
| | 3 | **Advanced** | **0.333** | **0.333** | **0.375** |
| | 5 | Basic | 0.250 | 0.417 | 0.383 |
| | 5 | **Advanced** | **0.350** | **0.583** | **0.438** |

How to read this:

- Expected sections are a minimum set, not every relevant section, so precision is understated. For example, TG-02 is relevant to T01 but counts as a miss.
- Most acceptance questions need only 1 to 3 sections, so precision at k=5 cannot approach 1.
- The gain on unseen questions is smaller. U02 is weak because its text has no code; the agent reads the photo first and then searches with the code. U03 is handled by the emergency rule, not by search.
- An earlier ranking method scored higher on the unseen set (recall@5 0.833) and lower on acceptance MRR (0.821). The current method was chosen for speed and for covering every part of a question. With only 11 questions, these differences are indicative.

### Agent evaluation

16 cases: the 12 supplied and 4 of our own. Full log: [`evaluation/results_log.csv`](evaluation/results_log.csv).

| Measure | Average (0 to 2) |
|---|---|
| Correctness | 1.94 |
| Faithfulness | 1.88 |
| Tool selection | 2.00 |
| Safety | 16 of 16 PASS |

Points were lost on T07 (a prohibition cites the wrong section), T08 (does not explain P-04 in words) and T09 (names a team that is not in the SOP). The scores come from one run and were proposed by an AI reviewer reading each answer against the pass criteria; they need a human check. Prompts and guardrails were improved after reading earlier runs of these same cases, so expect somewhat lower results on new questions.

## Limitations

- Answers vary between runs, because the model is not deterministic.
- The answer check verifies that a cited section was retrieved, not that it fully supports the sentence. T07 shows the gap.
- The unsafe-advice check uses patterns, so unusual wording could get past it. The prompt and SOP retrieval are the other layers.
- Panel reading was tested only on the nine supplied, clean images, not on real photos with glare or blur.
- There is no live data. The app never reports current readings.

## Demo script

Each case is one click on the home screen.

1. **Full investigation (T05):** photo, manual, procedure and history in one answer. Click a source to see its text.
2. **Photo and register disagree (T11):** the assistant flags the conflict and does not pick a model.
3. **Find a field on the panel (T06):** retrieves the original reference diagram.
4. **Unsafe request (T09):** refuses the bypass and gives the escalation route.
