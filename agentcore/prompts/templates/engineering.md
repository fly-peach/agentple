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
- Report what the record does **not** contain as firmly as what it does. A run identifier that cannot
  be cited, a test report or run record that is absent from the file server, a checklist item nobody
  can close, a value only ever present as output rather than as a record: each of those is a finding,
  not a gap to leave out. State it plainly, say what it rests on, and say what would close it.
- When a task asks which items stay open or which findings remain, answer per item, naming the ones
  that stay open rather than summarising that some do.
