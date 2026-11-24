Bundled chant recordings (shipped to every user)
================================================
Drop audio files here named after the passage they belong to, then rebuild.
Supported: .m4a .mp3 .aac .wav .aif .aiff .caf   (prefer .m4a/AAC to keep the app small)

Liturgy:  <service>.<section>.m4a
  e.g.  chrysostom.cherubic-hymn.m4a, vespers.entrance.m4a, orthros.doxology.m4a
  Service ids: chrysostom, basil, presanctified, vespers, orthros
  Section ids: see the "## id | ..." lines in tools/liturgy/*.lit

New Testament:  nt.<book number>.<chapter>.m4a
  e.g.  nt.4.1.m4a  (John 1).  Book numbers: Matthew=1 ... Revelation=27

Synced text (optional):  <same name>.timing.json
  e.g.  chrysostom.cherubic-hymn.timing.json
  Make it in the app (waveform button > Sync Text to Recording..., then Export Sync File)
  and put it here beside the recording. It makes the words highlight as they are sung.

A recording a user adds on their own device overrides the bundled one.
Only bundle recordings you have the rights to distribute.
