<p align="center"><img src="docs/card.png" alt="camprep" width="100%"></p>

<p align="center">
  <img src="https://img.shields.io/badge/python-3.10%2B-3776AB?logo=python&logoColor=white" alt="Python 3.10+">
  <img src="https://img.shields.io/badge/storage-SQLite-a78bfa?logo=sqlite&logoColor=white" alt="SQLite">
  <img src="https://img.shields.io/badge/license-MIT-5eead4" alt="MIT license">
</p>

camprep learns how Cambridge examiners award marks, using past question papers and mark schemes, and turns that into revision notes aimed at full marks.

It runs on your own computer and fetches nothing from the internet (the optional note-writing step calls the Claude API). You supply the PDFs.

## What it does

1. **ingest**: reads each question paper (`qp`) and its mark scheme (`ms`), splits them into question parts like `3(b)(ii)`, and matches every part to its marking points, mark codes (B1, M1, A1, C1) and allow/reject guidance. Everything goes into `camprep.db` (SQLite).
2. **analyze**: finds patterns across all the papers:
   - how each command word is marked (how many points per mark, how often working earns method marks, typical mark patterns such as `C1 A1`)
   - which topics carry the most marks and how often each appears across sessions
   - the phrases each topic's mark schemes keep rewarding (the keywords examiners look for)
   - question types that come back across years
   Each syllabus is analysed separately. Results go to `out/<syllabus>/report.md` and `out/<syllabus>/analysis.json`.
3. **notes**: writes one full-marks note per topic into `out/<syllabus>/notes/`: must-know content, the keywords that earn marks, command-word technique, how students lose marks, three new practice questions with mark schemes and model answers, and a checklist. Each note goes through an originality check that flags any line repeating past-paper wording.
4. **search**: finds past question parts similar to a query and shows their marking points.
5. **grade**: checks a typed answer against a past mark scheme and shows which marking points it hit or missed.
6. **export**: writes `out/finetune.jsonl` (question → marking points) so you can fine-tune your own model later.

## Setup

```bash
pip install -r requirements.txt
```

Python 3.10 or newer.

## Organising papers

Put the PDFs in one folder (subfolders are fine) and **keep Cambridge's file names**. Those names are how papers get paired with their mark schemes:

```
papers/
  9702_s23_qp_22.pdf   9702_s23_ms_22.pdf
  9702_w23_qp_21.pdf   9702_w23_ms_21.pdf
  5054_s24_qp_21.pdf   5054_s24_ms_21.pdf
```

`s` = May/June, `w` = Oct/Nov, `m` = Feb/March. Files without a partner are listed and skipped. More sessions give better patterns; 5+ years of one paper is a good start.

Files with the names used on cambridgeinternational.org also work, such as `567744-june-2024-question-paper-11.pdf` and `751747-2020-specimen-paper-1.pdf`. Put them in a folder named after the syllabus code (`papers/9709/...`), because those names don't contain the code.

### Downloading with grab

[grab](https://github.com/shahmahmudhasanrhythm/grab) can fetch the public papers from each subject's official past-papers page and sort them into per-syllabus folders. List the subjects in a text file (see `subjects_example.txt`), then run:

```bash
python grab.py --urls-file subjects.txt --ext pdf --depth 0 --out papers \
  --match "(question-paper|mark-scheme|specimen-paper)" --exclude "answer-booklet" --dry-run
```

Remove `--dry-run` to download. The public pages carry only a selection (recent sessions and specimen papers). Registered Cambridge schools can get the full archive through the School Support Hub.

## Run it

```bash
python -m camprep ingest papers/
python -m camprep analyze                                   # every syllabus, topics found automatically
python -m camprep --syllabus 9702 analyze --topics physics_topics.json   # one subject, your topic list
python -m camprep notes                                     # all topics
python -m camprep notes --topic Electricity                 # one topic
python -m camprep search "terminal velocity" -n 5
python -m camprep grade --item 42 --answer "air resistance increases until it equals weight"
python -m camprep export
```

Use `--syllabus 9702` before the command to work on one subject when your folder holds several. A topics file belongs to one subject, so `--topics` needs `--syllabus` when the database holds more than one.

### Topics

The auto-clustering works, but it gives topics names like `velocity / speed / distance`. For clean topic names, copy `topics_example.json` and list your syllabus's topics with a few keywords for each (the syllabus PDF's topic headings are a good source).

### Writing notes with Claude

```bash
pip install anthropic
export ANTHROPIC_API_KEY=sk-ant-...
python -m camprep notes
```

Without a key, `notes` writes a `*.prompt.md` file for each topic. Paste one into any chat model to get the note. Set `CAMPREP_MODEL` to pick a different model (default `claude-sonnet-5-5`).

## Training your own model

[![Open in Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/shahmahmudhasanrhythm/camprep/blob/main/notebooks/train_model.ipynb)

`notebooks/train_model.ipynb` fine-tunes Qwen2.5-1.5B-Instruct with LoRA on a free Colab T4 GPU, using the examples from `python -m camprep export`. It learns two tasks:

- **mark-scheme writer:** question + marks → marking points and mark codes
- **question writer:** subject, topic, command word and marks → a new question with its mark scheme

Whole papers are held out for testing. The notebook scores the model before and after training (share of the real marking points covered, and whether the mark codes are exactly right), shows side-by-side examples, and checks generated questions for 8-word runs copied from past papers. It saves the trained LoRA adapter as a zip file of about 70 MB.

## Things to check

- After `ingest`, look for papers marked `<- check this paper's layout`. Those split badly, usually because the paper is scanned (it needs OCR first) or uses an unusual layout. Mark schemes from about 2018 onwards (Question | Answer | Marks tables) parse best; older text-style ones use a fallback parser.
- `grade` matches keywords, not meaning, so "gets hotter" won't count for "temperature increases". It's for quick self-checks; for real marking, send the answer and the marking points to an LLM.
- Cambridge owns the papers and mark schemes. Keep the database, prompts and exports private. Notes are written in new words with new questions, but read the originality flags before sharing any note.

## Test without real papers

```bash
python tests/make_samples.py sample_papers   # 10 invented PDFs in Cambridge layout
python -m camprep ingest sample_papers && python -m camprep --syllabus 9999 analyze --topics topics_example.json
```

## License

MIT. See [LICENSE](LICENSE).
