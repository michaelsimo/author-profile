# Author profile

An author profile built from OpenAlex data for author record
[A5070201115](https://openalex.org/A5070201115).

- `index.html` (profile) and `detailed.html` (detailed analysis: all publications
  with filters, citations over time) are the page templates; `build_profile.py`
  fills them with data. Parts both pages use are kept in `index.html` only.
- `.github/workflows/update-profile.yml` rebuilds both pages every Friday at 02:00
  Zurich time (GitHub often starts it a few hours later), and also whenever the CV
  repository sends new PDFs, and publishes them with GitHub Pages. Use **Actions → Update author
  profile → Run workflow** to refresh it by hand.
- `selection.html` becomes `/selection/`: a page to filter the publications and tick
  the ones for the short CV. `selection.json` is written by the CV repository
  (`tools/selection_data.py` there); works that are newer than it are added at each
  rebuild. The ticks stay in the browser until they are sent to the CV repository.
- `cv/` holds the short and the long CV without funding and supervisees' names, linked at the top of the
  profile (also served under their old names, `cv-short.pdf` and `cv-full.pdf`). The CV repository replaces them every Friday and after changes; each
  change here rebuilds the site.
- Zenodo items are listed only under Open Science, Figshare and Publons entries nowhere
  (`OPEN_SCIENCE_SOURCES` and `IGNORED_SOURCES` in `build_profile.py`).
- `additions.json` holds works that OpenAlex does not have; they appear under All
  publications without citation figures, and not on the detailed page. `link` may be
  empty and `date` only a year. `group` marks a work whose byline names only a group.
- The OpenAlex API key is stored as the repository secret `OPENALEX_API_KEY`.

Data: OpenAlex (CC0).
