"""Rule set ``er5``: ``er4`` with the corrections of the independent M7 R4 review (finding F-11).

A stripped waveform export carries no sampling rate and no units. Its metadata is inherited from an instrument report
after the report was associated with the waveform by MATCHING the waveform's own peak amplitudes. Qualifying the
waveform's physical amplitudes with that inherited metadata would qualify the amplitudes with evidence that was chosen
because the amplitudes agree: the argument is circular. Under er5

* a waveform whose metadata is documented in its own file (full-header export) is unchanged;
* a waveform whose metadata was inherited through the amplitude match is NOT qualified for the sampled-signal and
  physical-amplitude profiles by that association alone: the profile is unresolved
  (``waveform_association_not_established``) until an independent documentary basis or an authorised human
  verification of the waveform's association (dimension ``deployment_identity``, target kind ``waveform``) exists;
  a blocking decision (rejected, disputed, stale, review required) is handled by the same gate as everywhere else;
* the content profile and the exploratory research access are unchanged: the waveform, its channels and the provisional
  association stay preserved and visible; ``waveform_association_circular_amplitude_match`` stays a limitation.

Measured values of instrument reports (``physical_observation``) never depended on the waveform association and are not
touched. ``er4`` above is unchanged: snapshots written under it are re-evaluated with it."""

from __future__ import annotations

from . import rules as R
from .er4 import Evaluator4

INHERITED = "corroborated_by_report"
GATED_PROFILES = ("waveform_signal/sampled_signal", "waveform_signal/physical_amplitude")


class Evaluator5(Evaluator4):
    rule_set = R.RULE_SET_5

    def waveform_rules(self) -> None:
        super().waveform_rules()
        for w in self.waveforms:
            if w["deployment_link_status"] != INHERITED:
                continue
            wid = w["waveform_id"]
            human = self.human("waveform", wid, "deployment_identity")
            for rule in GATED_PROFILES:
                res = self.results[(rule, wid)]
                # the association rests only on the amplitude match (auto=False): the metadata is not independent
                self.gate(res, "waveform_association", "deployment_identity", "A", human, False)
                res.dec = {"waveform_association": [human[0], list(human[1])]}
