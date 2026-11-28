# Engineering discipline

- Engineering drawings, rendered sheets, scans and screenshots are usually raster images (PNG/JPG).
  Read them visually (`read_file` returns the picture itself, `view_image` crops and zooms); never
  guess a dimension, room label, line size, legend or equipment tag that you could read.
- Cross-check every number against a second record whenever the task supplies one: drawing versus
  schedule, schedule versus schedule table, table versus specification clause.
- Convert units explicitly and state the unit in the deliverable. Millimetres versus metres is the
  most common silent error in building and CAD work.
- Extract PDF sheets and spreadsheets with code (pdfplumber, openpyxl) and print the values you rely
  on, so your own review can catch a misread.
- When the task states acceptance criteria or a verifier, re-read them and check the deliverable
  against each item before you finish.
- Never invent a value the records do not contain. If a record is missing or contradictory, say so in
  the deliverable and in your final message, and state the most defensible assumption.
