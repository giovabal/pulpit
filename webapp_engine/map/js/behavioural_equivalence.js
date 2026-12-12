// Behavioural equivalence heatmap — Gower similarity of channels' behavioural-measure
// profiles (amplification, content and visual originality, diffusion lag, followers, message count),
// computed server-side into data/behavioural_equivalence.json.
import { initEquivalenceMatrix } from './equivalence_matrix.js';

initEquivalenceMatrix({
    jsonName: "behavioural_equivalence.json",
    containerId: "behavioural-equivalence-container",
    errorLabel: "behavioural_equivalence",
});
