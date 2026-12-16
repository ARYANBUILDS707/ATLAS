# Screenshots

Dashboard captures from the Playwright tests (`frontend/e2e/dashboard.spec.ts`).

- `dashboard-*`: neutral offline grid; synthetic development data except those noted below.
- `final-*`: OpenStreetMap dark basemap. `final-02` and `final-03` show the real Florida 2024-08-16 scene; the others show synthetic data.
- `dashboard-sar-*-real` and `dashboard-manual-annotation`: real MC20 2023-09-24 Sentinel-1 data (the annotation is a test drawing, not an observation).

- `product-*`: operator mode and research mode with the REAL High Island 2023-07-12 case (Sentinel-1, NOAA AIS, ERA5, Copernicus Marine), loaded through the API; OpenStreetMap street basemap.
- `hi-*`: the High Island case before the owner's review.
- `release-*`: operator mode with the REAL High Island case; `release-08` shows the redesigned research mode.
- `research-*`: the six research-mode sections (D132) with the REAL High Island case and run `c72cbe24`, loaded through the API at 1440x900 (`01b` data-management drawer, `03b` technical-details drawer, `04b` selected vessel, `06b` attribution charts); dark nautical basemap.

Earlier captures show no real investigation: attribution results on screen come from synthetic cases.

Attribution: map data © OpenStreetMap contributors (ODbL). Contains modified Copernicus Sentinel data 2023 and 2024. ERA5 (CC BY 4.0) and Copernicus Marine Service data; NOAA MarineCadastre AIS (public domain).
