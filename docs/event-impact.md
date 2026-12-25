# Event impact

*Did the network change when the event happened?*

Analysts record events in **Manage → Events**: a date, a subject, a type and, optionally, the labels the event concerns (its *scope* — e.g. *Nation: Germany* for a national ban). The web app draws them as lines on its charts. `--event-impact` (Outputs → *Event impact*) tests them: for each event inside the data it fits an **interrupted time series** (ITS) to the network's weekly activity around the event's date, and asks whether the level or the trend of each series changed at the event beyond what the weeks before predict.

---

## The weekly series

Weeks run Monday to Sunday in local calendar days (`TIME_ZONE`), the convention of every date filter in Pulpit; the event's own week counts as *after*. The first and the last week of the data are counted like any other, though the first message and the last one seldom fall on a week's edge: a crawl or an `--enddate` that stops mid-week leaves the last week short, and for an event whose window reaches the end of the data that low last point weighs on the slope. The series cover the export's scope — the observed channels of the full-range graph, inside their in-target periods and the date window (with an environment level, the in-target channels among them: [the environment is the control](#with-an-environment-level-the-control-series), never the subject):

| Metric | What it counts | Modelled as |
| :-- | :-- | :-- |
| Messages posted | every message | log(1 + count) |
| Forwards posted | messages with a forward header | log(1 + count) |
| Active channels | channels posting that week | log(1 + count) |
| New channels | channels posting their first in-scope message; one that already posted before `--startdate` is not new, while one that enters the target at a date is new on it | log(1 + count) |
| In-scope citations | forwards (and, with `--mentions`, `t.me/` links and @handles) between observed channels — the events the citation graph is built from, less the text and image copies (`--near-copy-edges`, `--image-copy-edges`), which the graph counts when they are on and these series do not | log(1 + count) |
| Imported share | forwards whose source is outside the scope, among the forwards of another channel's posts (a channel re-posting itself counts on neither side) | share |
| Citation concentration | Herfindahl index of the week's citations over the cited channels (1 = every citation to one channel) | share |
| Cross-label share (one per partition label group) | citations whose citing and cited channels hold different labels in the group at that date, among the citations whose two channels both hold one — e.g. the cross-border share for a Nation group | share |

Counts are modelled on log(1 + count): a **level change** is then roughly a proportional change (0.1 ≈ +10%, reported as a % in the table), and the model is not dominated by the network's growth. A share resting on fewer than 5 events in a week is left missing rather than read as noise.

## The model

**Unscoped event — segmented regression** (Wagner et al. 2002; Lopez Bernal, Cummins & Gasparrini 2017), over ±W weeks around the event (`--event-window-weeks`, default 26):

> y = β₀ + β₁·t + β₂·post + β₃·t·post

with t in weeks from the event's week. **β₂** is the level change at the event, **β₃** the change in slope after it.

**Scoped event — comparative ITS** (Linden 2015; Lopez Bernal, Cummins & Gasparrini 2018 on what a control series adds to an interrupted time series). The *affected* series covers the channels holding one of the event's labels at each message's date (a container label — e.g. a continent — counts through its child labels); the *comparison* series covers every other in-target channel. Both are stacked, with the group and its interactions added; the effects are the group × post terms. A movement-wide shift that moves both groups alike cancels out, so what is left is the change specific to the affected channels.

### With an environment level: the control series

An event without labels has no comparison series of its own: its test is the weakest of the two designs, since whatever else happened that week reads as the event's effect. An analysis with an environment level (`--environment-depth`, the out-of-target channels the target cites, see [The environment](environment.md)) has one to offer. The environment channels then join no tested series, and no scoped event's comparison either: the series of the network are those of the in-target channels, as they are without an environment level. And each unscoped event is fitted twice:

- **on its own series**, the segmented regression above;
- **against the environment**, the comparative model above with the in-target channels as the affected series and the environment channels as the comparison. A shift that moved the whole platform that week — an outage, a change in Telegram's rules, a news cycle everybody followed — moves both and cancels out.

Both are reported, the second under *Against the environment* on the page and as rows of their own in the tables (`Compared with`: *the environment*). Lopez Bernal, Cummins & Gasparrini (2018) ask for exactly this, the uncontrolled and the controlled series planned together and given the same prominence, and say how to read them together:

| The series' own test | Against the environment | Reading |
| :-- | :-- | :-- |
| an effect | an effect | the target changed, and its surroundings did not: the stronger finding |
| an effect | none | the environment changed as well: something that reached both that week |
| none | an effect | the difference may come from a change of the environment alone |

On series made for the purpose, a step of the whole platform was flagged by the series' own test for 20 to 73% of the events and by the test against the environment for 6 to 7%, its rate when nothing happens at all. The control costs something where the two series have nothing in common: a step of the target alone was then found for 45% of the events against 74%, the difference of two series being noisier than one. Where they share a weekly noise as large as their own, the two tests found it as often.

**What the environment is not.** A control should be exposed to the same outside events and untouched by the event itself (Lopez Bernal et al. 2018), and the environment is tied to the target by construction: it is made of the channels the target cites. An event that hits the target can reach it, and the test against the environment then reads less than the whole effect: with half of a step spilled over, half of it. Read a missing effect there as *not specific to the target*, not as *no effect*. A count metric is tested against the environment only when the environment posted in at least 8 weeks on each side of the event, and the cross-label shares hardly ever are: its channels hold no in-target label, and seldom any other.

The window is cut at the edges of the data; each side needs at least 8 non-missing weeks, else the metric is reported as *not enough weeks*. An effect read on a cut window rests on fewer weeks and is less precise: its placebos are cut the same way (see below), so its placebo p still means what it says, but a real effect is harder to tell.

## Inference

Weekly series are autocorrelated — a busy week tends to follow a busy week — so ordinary standard errors are too small. Pulpit reports two p-values per effect:

- **p (HAC)** — from Newey–West heteroskedasticity- and autocorrelation-consistent standard errors (the estimator of Newey & West 1987, Bartlett kernel, with the lag fixed at ⌊4(T/100)^{2/9}⌋ — the value Newey & West 1994 start their own choice of the lag from, and a common rule of thumb), computed within each stacked series. The p-value is read two-sided on the normal distribution, with no correction for the fifty-odd weeks it rests on. Where a share metric has weeks under its floor, those weeks are left out and the others closed up, so a lag there spans the gap.
- **p (placebo)** — an *in-time placebo* (the falsification check of Abadie, Diamond & Hainmueller 2015; forming a p-value over every admissible week is Pulpit's own use of it): the same model refitted with the break at every other admissible week — the same window as the event's inside the data (as many weeks before and after: an event near the end of the data, fitted on a short side, is compared with breaks fitted on that short side, since an effect read on ten weeks varies far more than one read on twenty-six), more than half a window away from every recorded event — and the share of placebo effects at least as large as the observed one, (#|β̂_placebo| ≥ |β̂| + 1)/(K + 1). It needs no assumption about the shape of the errors and asks the right question for bursty data: *is this week's break unusual for this series?* It is approximate all the same: placebo windows a week apart share nearly all their weeks, so K dates are worth far fewer independent comparisons, about the length of the data in windows. On pure noise it flags a slope change 10–14% of the time at the 5% level with about two years of weeks, and about 6% from three and a half years on. With fewer than 19 admissible dates it is flagged as too coarse to read; with a short series, read a placebo p near 0.05 as weak.

**q** — Benjamini–Hochberg (1995) false-discovery control of the placebo p-values across all events × metrics, the tests against the environment included, separately for the level and the slope effects.

## Reading it

- **Read the placebo p and q first.** HAC p-values can look impressive on a bursty series where placebo dates regularly show breaks as large. A small HAC p with a large placebo p means *the series often jumps like this*. Simulations of interrupted time series find the same of every method tried on short autocorrelated series, Newey–West among them: the autocorrelation is underestimated and the standard errors come out too small (Turner et al. 2021).
- **Level vs slope.** A level change is a step at the event (e.g. channels going silent at once); a slope change a bend in the trend (e.g. growth slowing afterwards). Look at the chart: the dashed line continues the pre-event trend — what the model expects without the event. For a scoped event it is the affected channels' own trend with the change the comparison channels showed at the event added: what the model expects of them had they moved as the others did.
- **Scoped events.** A positive level change for a Nation-scoped event means the affected channels moved up *relative to the others*; check the comparison series in the chart to see whether the affected group rose or the rest fell.
- **Unscoped events, with an environment level.** Read the two tables of the event together, as in [the table above](#with-an-environment-level-the-control-series). In the chart the two series have an axis each, of the same height in units: the environment is some ten or a hundred times the target, and on one axis both would be flat lines.
- **Events close together** are flagged *other events fall inside this window*: their effects are mixed, and one event's window contains the other's break.

## Guardrails

- **The date is the analyst's.** The test is only as good as the event date: a ban announced on Monday and enforced on Friday may straddle two weeks. Record the date the network could react to.
- **Association, not cause.** An ITS rules out a continuation of the pre-event trend; it does not rule out another cause at the same time. The comparative design rules out movement-wide causes for scoped events, and the test against the environment platform-wide ones for the others; unrelated simultaneous events remain.
- **One-degree data.** Citation counts are forwards and mentions as Telegram records them; deleted channels and messages take their citations with them, so a takedown wave lowers the series both by changing behaviour and by removing the record. Compare with the vacancy list.
- **Linear trends.** The model assumes a straight trend on each side over ±W weeks; with strong seasonality or non-linear growth, shorten the window.
- **Coverage.** The weekly series start with the first in-scope message; early weeks of a young network are small and noisy, which also widens the placebo distribution (conservative).

## Outputs

- `data/event_impact.json` — the weekly series of the network and, per event, every metric's coefficients, standard errors, p-values, q, and the fitted lines and counterfactual for the charts; with an environment level, the environment's weekly series and each unscoped event's `control` block, the same figures against the environment.
- `event_impact.html` (with `--html`) — a weekly overview with the events marked and one card per event with a chart and the effects table.
- `event_impact.xlsx` (with `--xlsx`: `Effects`, `Weekly series` and, with an environment level, `Environment series`) and `event_impact.csv` (with `--csv`, the effects). An effect's row says its design and what it is compared with: nothing, the other in-target channels, or the environment.
- With a timeline export, the period navigators mark the periods containing events.

The fixed parameters — the week rule, the share floor, the minimum weeks per side, the placebo rule, the affected-channel rule and the rule of the environment as control — are listed in each export's `PARAMETERS.md`.

## References

- Abadie, A., Diamond, A. & Hainmueller, J. (2015) "Comparative politics and the synthetic control method." *American Journal of Political Science* 59(2):495–510. [doi:10.1111/ajps.12116](https://doi.org/10.1111/ajps.12116) — in-time placebo tests.
- Benjamini, Y. & Hochberg, Y. (1995) "Controlling the false discovery rate: a practical and powerful approach to multiple testing." *Journal of the Royal Statistical Society B* 57(1):289–300. [doi:10.1111/j.2517-6161.1995.tb02031.x](https://doi.org/10.1111/j.2517-6161.1995.tb02031.x)
- Lopez Bernal, J., Cummins, S. & Gasparrini, A. (2017) "Interrupted time series regression for the evaluation of public health interventions: a tutorial." *International Journal of Epidemiology* 46(1):348–355. [doi:10.1093/ije/dyw098](https://doi.org/10.1093/ije/dyw098)
- Lopez Bernal, J., Cummins, S. & Gasparrini, A. (2018) "The use of controls in interrupted time series studies of public health interventions." *International Journal of Epidemiology* 47(6):2082–2093. [doi:10.1093/ije/dyy135](https://doi.org/10.1093/ije/dyy135) — the comparative design; what a control series must be, the contamination of a control, and the uncontrolled and the controlled series reported and read together.
- Linden, A. (2015) "Conducting interrupted time-series analysis for single- and multiple-group comparisons." *The Stata Journal* 15(2):480–500. [doi:10.1177/1536867X1501500208](https://doi.org/10.1177/1536867X1501500208)
- Newey, W.K. & West, K.D. (1987) "A simple, positive semi-definite, heteroskedasticity and autocorrelation consistent covariance matrix." *Econometrica* 55(3):703–708. [doi:10.2307/1913610](https://doi.org/10.2307/1913610)
- Newey, W.K. & West, K.D. (1994) "Automatic lag selection in covariance matrix estimation." *Review of Economic Studies* 61(4):631–653. [doi:10.2307/2297912](https://doi.org/10.2307/2297912)
- Turner, S.L., Forbes, A.B., Karahalios, A., Taljaard, M. & McKenzie, J.E. (2021) "Evaluation of statistical methods used in the analysis of interrupted time series studies: a simulation study." *BMC Medical Research Methodology* 21:181. [doi:10.1186/s12874-021-01364-0](https://doi.org/10.1186/s12874-021-01364-0)
- Wagner, A.K., Soumerai, S.B., Zhang, F. & Ross-Degnan, D. (2002) "Segmented regression analysis of interrupted time series studies in medication use research." *Journal of Clinical Pharmacy and Therapeutics* 27(4):299–309. [doi:10.1046/j.1365-2710.2002.00430.x](https://doi.org/10.1046/j.1365-2710.2002.00430.x)

*The figures this page quotes from simulations and from a real corpus can be measured again: each has a script, listed in [validation/README.md](../validation/README.md) with the section it backs.*

---

← [Pulpit](../README.md) · [Documentation](README.md) · [Getting started](getting-started.md) · [Your first map](first-map.md) · [Workflow](workflow.md)

<img src="../webapp_engine/static/pulpit_logo.svg" alt="" width="80">
