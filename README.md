# Author profile

A one-page author profile built from OpenAlex data for author record
[A5070201115](https://openalex.org/A5070201115).

- `index.html` is the page template, `build_profile.py` fills it with data.
- `.github/workflows/update-profile.yml` rebuilds the page on the 1st and
  15th of every month and publishes it with GitHub Pages. Use **Actions → Update author
  profile → Run workflow** to refresh it by hand.
- The OpenAlex API key is stored as the repository secret `OPENALEX_API_KEY`.

Data: OpenAlex (CC0).
