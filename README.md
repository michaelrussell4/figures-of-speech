# Figures of Speech

**Primary-source historical dossiers challenging modern presentism, secular erasure, and internet caricature.**

Live site: **https://michaelrussell4.github.io/figures-of-speech/**

## Profiled Figures (17 Live Dossiers · 105 Sources · 6,518,591 Cleaned Words)

- **Socrates** (*470–399 BCE*) — Plato (*Apology*, *Crito*, *Phaedo*), Xenophon (*Memorabilia*, *Apology*), and Aristophanes (*The Clouds*).
- **Marcus Aurelius** (*121–180 CE*) — *Meditations* (George Long), complete Fronto correspondence (Haines Loeb Vol. 1), and Eusebius's *Ecclesiastical History* Book V (*Martyrs of Lyons*).
- **Hildegard of Bingen** (*1098–1179*) — 1146 Letter to Bernard of Clairvaux, 1154 Letter to Eleanor of Aquitaine, Columbia Epistolae catalog, 1922 German anthology (*Schriften* + EN translation), and Johannes May's 1911 *Lebensbild*.
- **Joan of Arc** (*c. 1412–1431*) — Complete 1431 Rouen Trial English transcripts (Murray 1902), Quicherat *Procès* Tome I (French + EN companion), and Gower's archival trial & rehabilitation documents (1893).
- **Christopher Columbus** (*c. 1451–1506*) — First Voyage *Diario*, 1492 Privileges, Treaty of Tordesillas, 1500 Juana de la Torre letter, *Libro de las Profecías*, and Las Casas.
- **Thomas More** (*1478–1535*) — *Utopia* (1516), *Dialogue of Comfort Against Tribulation* (1534), William Roper's *Life* (1556), Tower letters to Margaret Roper (1534), Guildhall trial indictment, and the 1535 Paris Newsletter.
- **Galileo Galilei** (*1564–1642*) — 1615 *Letter to Grand Duchess Christina*, Cardinal Bellarmine's letters/certificate, 1633 depositions/sentence/abjuration, and Favaro's Vatican dossier.
- **Blaise Pascal** (*1623–1662*) — *Pensées* (with the *Mémorial* of November 23, 1654), *The Provincial Letters* (1657), and *Thoughts, Letters, and Opuscules* (Wight 1890).
- **Isaac Newton** (*1643–1727*) — *Principia*, *Opticks*, *Prophecies of Daniel*, and *The Newton Project* theological, alchemical, and Royal Mint archives.
- **Gottfried Wilhelm Leibniz** (*1646–1716*) — *Theodicy* (1710), *Monadology* (1714), *Philosophical Works* (1890), and the 1717 *Leibniz–Clarke Correspondence*.
- **Johann Sebastian Bach** (*1685–1750*) — Forkel (1802) and Philipp Spitta's documentary appendices (Arnstadt consistory, Weimar arrest, 1730 *Entwurf* & Erdmann letter).
- **Johnny Appleseed (John Chapman)** (*1774–1845*) — Haley (1871), Henry Howe (1848), 1922 witness recollections, and Emanuel Swedenborg's *Heaven and Hell*.
- **Brigham Young** (*1801–1877*) — *Journal of Discourses* Vols. 1–2, *Discourses of Brigham Young*, and Utah territorial/Office Files archival records.
- **Joseph Smith** (*1805–1844*) — *The Joseph Smith Papers* (1832 & 1838 First Visions, 1839 Liberty Jail letter, 1842 Wentworth Letter, 1844 King Follett Discourse & Nauvoo Council minutes), Lucy Mack Smith memoir, and *Book of Mormon*.
- **Oscar Wilde** (*1854–1900*) — *De Profundis*, *Ballad of Reading Gaol*, *Soul of Man*, *Intentions*, and 1906 shorthand reports of the 1895 trials.
- **Napoleon Hill** (*1883–1970*) — *The Law of Success* (1928) audited against Andrew Carnegie's *Autobiography* (1920), *Think and Grow Rich* metadata, and 1908–1920 legal/FTC archival records.
- **Mother Teresa** (*1910–1997*) — 1979 Oslo Nobel speeches, Vatican 2003/2016 dossiers, *Lancet* medical records, India 1985 NDPS Act palliative context, and *Come Be My Light*.

## Quick Start

### Python Corpus CLI (via `uv`)

```powershell
uv sync
uv run figures-of-speech status
uv run figures-of-speech fetch
uv run figures-of-speech clean
uv run figures-of-speech index
uv run figures-of-speech search '"Swedenborg"' --figure johnny-appleseed
```

Note: Raw downloads under `corpus/*/raw/` are gitignored and reproducible anytime with `uv run figures-of-speech fetch`. Browser search is exported as per-figure JSON shards (`site/public/data/search-manifest.json` + `site/public/data/search/<figure>.json`), while `corpus/search.db` indexes 100% of every passage locally with SQLite FTS5 + BM25.

### Static Site (`site/`)

```powershell
cd site
npm install
npm run dev      # http://localhost:4321/figures-of-speech/
npm run build    # outputs to site/dist/
```
