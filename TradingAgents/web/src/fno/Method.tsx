import { Card } from '../components/ui.tsx'

const ROWS: [string, string][] = [
  ['Verdict', 'score = 100 x sum(weight x freshness x input) / sum(weight x freshness), over inputs that have data. Weights: option flow 25, futures 20, OI levels 20, participants 15, PCR 10, volatility 10, price action 10. Freshness: live 1.0, delayed 0.7, end of day 0.8, stale left out. Under 3 inputs or under 35% of the weight gives no verdict.'],
  ['Confidence', 'inputs available x average freshness x (0.5 + 0.5 x agreement). Agreement is the weight share of sizeable inputs that point the same way as the verdict. High from 0.55, medium from 0.30.'],
  ['Conflicting', 'Bullish and bearish inputs of real size (at least 0.3) each carry at least 35% of the weight while the score is under 35 in size.'],
  ['ATM, step, window', 'ATM is the listed strike nearest the spot. The step is read from the listed strikes around it, so BANKNIFTY-style mixed gaps and stocks work without a fixed value. The window is the strikes within 1.5 expected moves of the spot, at least 4 and at most 30 each side.'],
  ['Expected move', 'spot x ATM IV% x sqrt(days to expiry / 365): the one-standard-deviation move the options price to expiry. It is a range, not a forecast.'],
  ['Strike activity', 'A premium move and an OI move, each larger than the chain\u2019s own noise (1.5 x robust sigma, with a 1% floor), and an OI change of at least 0.1x a typical strike\u2019s OI on that side (the median across the window). Premium up and OI up on a call is call buying; premium down and OI up is call writing; down with OI down is long unwinding; up with OI down is short covering. Puts mirror this. Strength is the weaker of the move size against the noise and the change against a typical strike\u2019s OI (0.1x, 0.5x, 1x).'],
  ['Option flow input', '(bullish OI - bearish OI) / (bullish OI + bearish OI) over significant contracts. Put writing, call buying and call short covering are bullish; call writing, put buying and put short covering bearish; the two unwinding states count half.'],
  ['Liquidity', 'For every CE/PE: bid, ask, bid quantity, ask quantity, spread as a percentage of the mid, and day volume. Bad quote books (missing, one-sided or crossed) are flagged and never filled. OI/volume tells contract activity, not the identity of buyers or sellers.'],
  ['OI levels input', '0.5 x asymmetry + proximity (up to +0.5 near support, down to -0.5 near resistance) + status (+/-0.3 for support building or weakening, the opposite for resistance).'],
  ['PCR', 'Total put OI / total call OI. Below 0.5 or above 1.6 is flagged crowded and counts half in the verdict. The input is 0.6 x clip((PCR - 1) / 0.5) + 0.4 x clip(PCR change - 1).'],
  ['Max pain', 'The strike P that minimises sum(call OI x max(0, P - K)) + sum(put OI x max(0, K - P)). A pin tendency near expiry, not a prediction.'],
  ['Skew', 'Put IV minus call IV at the 25-delta pair (or the strikes half an expected move away). A positive value means downside protection is richer than upside.'],
  ['Futures input', 'Long build-up +1, short covering +0.5, short build-up -1, long unwinding -0.5, plus 0.25 x clip(basis z / 2).'],
  ['Participants input', 'FII score = 0.5 futures + 0.2 options + 0.2 cash + 0.1 Pro. Futures use net % of positions and its day change; options use the call-minus-put stance; cash is tanh(net Rs crore / 4000). Halved for stocks because the files are market-wide.'],
  ['Volatility input', '-0.6 x clip(VIX move z / 2) - 0.4 x clip(skew ratio / 0.2): a rising VIX and put-rich skew lean bearish.'],
  ['Price action input', 'The latest daily move of the underlying against its own typical daily move (z-score bands), as a score from -10 to +10 over 10.'],
]

export function MethodPanel() {
  return (
    <Card title="How every number is calculated" meta="Rule version v1">
      <details className="fno-method">
        <summary>Show the formulas</summary>
        <dl className="fno-method-list">
          {ROWS.map(([term, text]) => (
            <div key={term}>
              <dt>{term}</dt>
              <dd>{text}</dd>
            </div>
          ))}
        </dl>
        <p className="muted">Observed values (OI, premium, volume, positions) are kept apart from inferred labels. Nothing is estimated to fill a gap: a missing dataset shows Data unavailable and is left out of the verdict. None of this is a forecast or advice.</p>
      </details>
    </Card>
  )
}
