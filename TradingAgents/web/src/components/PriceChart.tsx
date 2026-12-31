import {
  CandlestickSeries,
  ColorType,
  CrosshairMode,
  HistogramSeries,
  LineSeries,
  LineStyle,
  createChart,
  createSeriesMarkers,
  type CandlestickData,
  type IChartApi,
  type IPriceLine,
  type ISeriesApi,
  type ISeriesMarkersPluginApi,
  type SeriesMarker,
  type Time,
} from 'lightweight-charts'
import { useEffect, useRef, useState, type KeyboardEvent } from 'react'
import { snapToBar, toChartTime } from '../lib/chartTime.ts'
import { fmtOi, fmtPrice, fmtRatio } from '../lib/format.ts'
import type { Chart, ChartIndicatorPoint } from '../model.ts'

const GREEN = '#26c485'
const RED = '#f0455d'
const BLUE = '#4f8cff'
const AMBER = '#f2b84b'
const MUTED = '#8a92a1'
const EMPTY_INDICATORS: ChartIndicatorPoint[] = []

interface Handles {
  chart: IChartApi
  candles: ISeriesApi<'Candlestick'>
  closeLine: ISeriesApi<'Line'>
  volume: ISeriesApi<'Histogram'>
  ema20: ISeriesApi<'Line'>
  ema50: ISeriesApi<'Line'>
  ema200: ISeriesApi<'Line'>
  vwap: ISeriesApi<'Line'>
  markers: ISeriesMarkersPluginApi<Time>
  lines: IPriceLine[]
  levelHost: ISeriesApi<'Candlestick'> | ISeriesApi<'Line'> | null
}

export function PriceChart({ chart, timeframe }: { chart: Chart; timeframe: string }) {
  const host = useRef<HTMLDivElement>(null)
  const indicatorMenu = useRef<HTMLDivElement>(null)
  const handles = useRef<Handles | null>(null)
  const fitted = useRef('')
  const [hoverTime, setHoverTime] = useState<string | null>(null)
  const [style, setStyle] = useState<'candles' | 'line'>('candles')
  const [showVolume, setShowVolume] = useState(true)
  const [showEma, setShowEma] = useState(true)
  const [showVwap, setShowVwap] = useState(false)
  const [showPatterns, setShowPatterns] = useState(true)
  const [magnet, setMagnet] = useState(true)
  const [showIndicators, setShowIndicators] = useState(false)
  const [range, setRange] = useState<'short' | 'medium' | 'long' | 'all' | 'custom'>('all')
  const daily = timeframe === '1d' || timeframe === '1w'
  const indicatorPoints = chart.indicators ?? EMPTY_INDICATORS
  const indicatorAvailability = {
    ema: indicatorPoints.some((point) => point.ema20 != null || point.ema50 != null),
    vwap: indicatorPoints.some((point) => point.vwap != null),
  }

  useEffect(() => {
    const api = createChart(host.current!, {
      autoSize: true,
      layout: {
        background: { type: ColorType.Solid, color: 'transparent' },
        textColor: MUTED,
        fontFamily: "'Inter Variable', system-ui, sans-serif",
        fontSize: 11,
        attributionLogo: false, // it covered the volume bars; the link below keeps the licence's attribution
      },
      grid: { vertLines: { visible: false }, horzLines: { color: '#1a2029' } },
      rightPriceScale: { borderVisible: false },
      timeScale: { borderVisible: false, rightOffset: 4, minBarSpacing: 3 },
      crosshair: { mode: CrosshairMode.Normal },
    })
    const candles = api.addSeries(CandlestickSeries, {
      upColor: GREEN,
      downColor: RED,
      wickUpColor: GREEN,
      wickDownColor: RED,
      borderVisible: false,
      lastValueVisible: true,
      priceLineVisible: true,
    })
    candles.priceScale().applyOptions({ scaleMargins: { top: 0.08, bottom: 0.25 } })
    const closeLine = api.addSeries(LineSeries, { color: BLUE, lineWidth: 2, visible: false })
    const volume = api.addSeries(HistogramSeries, {
      priceFormat: { type: 'volume' },
      priceScaleId: 'volume',
      lastValueVisible: false,
      priceLineVisible: false,
    })
    volume.priceScale().applyOptions({ scaleMargins: { top: 0.82, bottom: 0 } })
    const ema20 = api.addSeries(LineSeries, { color: '#4f8cff', lineWidth: 1, lastValueVisible: false, priceLineVisible: false })
    const ema50 = api.addSeries(LineSeries, { color: AMBER, lineWidth: 1, lastValueVisible: false, priceLineVisible: false })
    const ema200 = api.addSeries(LineSeries, { color: '#b48cff', lineWidth: 1, lastValueVisible: false, priceLineVisible: false })
    const vwap = api.addSeries(LineSeries, { color: '#2dd4bf', lineWidth: 2, lineStyle: LineStyle.Dashed, visible: false, lastValueVisible: false, priceLineVisible: false })
    const markers = createSeriesMarkers(candles, [])
    handles.current = {
      chart: api, candles, closeLine, volume, ema20, ema50, ema200, vwap, markers,
      lines: [], levelHost: null,
    }

    api.subscribeCrosshairMove((param) => {
      const point = param.seriesData.get(candles) as CandlestickData<Time> | undefined
        ?? param.seriesData.get(closeLine) as { time: Time } | undefined
      setHoverTime(point ? String(point.time) : null)
    })
    api.subscribeDblClick(() => {
      api.timeScale().fitContent()
      setRange('all')
    })
    return () => {
      api.remove()
      handles.current = null
      fitted.current = ''
    }
  }, [])

  useEffect(() => {
    handles.current?.chart.applyOptions({ crosshair: { mode: magnet ? CrosshairMode.Magnet : CrosshairMode.Normal } })
  }, [magnet])

  useEffect(() => {
    if (!showIndicators) return
    const onPointerDown = (event: PointerEvent) => {
      if (!indicatorMenu.current?.contains(event.target as Node)) setShowIndicators(false)
    }
    const onKeyDown = (event: globalThis.KeyboardEvent) => {
      if (event.key === 'Escape') setShowIndicators(false)
    }
    document.addEventListener('pointerdown', onPointerDown)
    document.addEventListener('keydown', onKeyDown)
    return () => {
      document.removeEventListener('pointerdown', onPointerDown)
      document.removeEventListener('keydown', onKeyDown)
    }
  }, [showIndicators])

  const showRange = (next: Exclude<typeof range, 'custom'>) => {
    const h = handles.current
    if (!h || chart.bars.length === 0) return
    setRange(next)
    if (next === 'all') {
      h.chart.timeScale().fitContent()
      return
    }
    const counts = { short: 25, medium: 75, long: 150 }
    const count = counts[next]
    h.chart.timeScale().setVisibleLogicalRange({ from: Math.max(0, chart.bars.length - count), to: chart.bars.length + 2 })
  }

  const zoom = (factor: number) => {
    const scale = handles.current?.chart.timeScale()
    const visible = scale?.getVisibleLogicalRange()
    if (!scale || !visible) return
    const width = visible.to - visible.from
    const center = (visible.from + visible.to) / 2
    const nextWidth = Math.max(8, Math.min(chart.bars.length + 4, width * factor))
    scale.setVisibleLogicalRange({ from: center - nextWidth / 2, to: center + nextWidth / 2 })
    setRange('custom')
  }

  const handleChartKey = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.key === '+' || event.key === '=') zoom(0.8)
    else if (event.key === '-') zoom(1.25)
    else if (event.key === '0') showRange('all')
    else return
    event.preventDefault()
  }

  useEffect(() => {
    const h = handles.current
    if (!h) return
    h.chart.applyOptions({ timeScale: { timeVisible: !daily, secondsVisible: false } })
    h.candles.setData(chart.bars.map((bar) => ({
      time: bar.time as Time, open: bar.open, high: bar.high, low: bar.low, close: bar.close,
    })))
    h.closeLine.setData(chart.bars.map((bar) => ({ time: bar.time as Time, value: bar.close })))
    h.volume.setData(chart.bars.map((bar) => ({
      time: bar.time as Time,
      value: bar.volume,
      color: bar.close >= bar.open ? 'rgba(38,196,133,0.58)' : 'rgba(240,69,93,0.58)',
    })))
    h.candles.applyOptions({ visible: style === 'candles' })
    h.closeLine.applyOptions({ visible: style === 'line' })
    h.volume.applyOptions({ visible: showVolume })

    const setIndicator = (series: ISeriesApi<'Line'>, key: keyof ChartIndicatorPoint) => {
      series.setData(indicatorPoints.flatMap((point) => point[key] == null
        ? []
        : [{ time: point.time as Time, value: point[key] as number }]))
    }
    setIndicator(h.ema20, 'ema20')
    setIndicator(h.ema50, 'ema50')
    setIndicator(h.ema200, 'ema200')
    setIndicator(h.vwap, 'vwap')
    h.ema20.applyOptions({ visible: showEma && indicatorAvailability.ema })
    h.ema50.applyOptions({ visible: showEma && indicatorAvailability.ema })
    h.ema200.applyOptions({ visible: showEma && indicatorAvailability.ema })
    h.vwap.applyOptions({ visible: showVwap && indicatorAvailability.vwap })

    if (h.levelHost) {
      for (const line of h.lines) h.levelHost.removePriceLine(line)
    }
    h.lines = []
    h.levelHost = style === 'candles' ? h.candles : h.closeLine
    const addLine = (price: number | null, color: string, title: string) => {
      if (price == null) return
      const target = style === 'candles' ? h.candles : h.closeLine
      h.lines.push(target.createPriceLine({ price, color, lineWidth: 1, lineStyle: LineStyle.Dashed, axisLabelVisible: true, title }))
    }
    addLine(chart.resistance, RED, 'Resistance')
    addLine(chart.support, GREEN, 'Support')

    const times = chart.bars.map((bar) => bar.time)
    const marks: SeriesMarker<Time>[] = []
    if (showPatterns) {
      for (const pattern of chart.patterns) {
        const time = snapToBar(times, toChartTime(pattern.at, daily))
        if (time == null) continue
        marks.push({
          time: time as Time,
          position: pattern.direction === 'bearish' ? 'aboveBar' : 'belowBar',
          shape: pattern.direction === 'bearish' ? 'arrowDown' : pattern.direction === 'bullish' ? 'arrowUp' : 'circle',
          color: pattern.direction === 'bearish' ? RED : pattern.direction === 'bullish' ? GREEN : BLUE,
          text: pattern.name,
        })
      }
    }
    marks.sort((a, b) => (a.time < b.time ? -1 : a.time > b.time ? 1 : 0))
    h.markers.setMarkers(marks)

    const fitKey = `${timeframe}:${chart.bars.length > 0}`
    if (fitted.current !== fitKey) {
      h.chart.timeScale().fitContent()
      fitted.current = fitKey
    }
  }, [chart, daily, indicatorAvailability.ema, indicatorAvailability.vwap, indicatorPoints, showEma, showPatterns, showVolume, showVwap, style, timeframe])

  const shown = (hoverTime ? chart.bars.find((bar) => String(bar.time) === hoverTime) : null) ?? chart.bars.at(-1) ?? null
  const shownIndicator = shown
    ? indicatorPoints.find((point) => String(point.time) === String(shown.time))
    : null
  return (
    <div className="chart-shell">
      <div className="chart-toolbar">
        <div className="chart-tool-scroll">
          <div className="chart-tools" role="group" aria-label="Chart style">
            <button type="button" className={style === 'candles' ? 'active' : ''} aria-pressed={style === 'candles'} onClick={() => setStyle('candles')}>Candles</button>
            <button type="button" className={style === 'line' ? 'active' : ''} aria-pressed={style === 'line'} onClick={() => setStyle('line')}>Line</button>
          </div>
          <div className="chart-range" role="group" aria-label="Visible range">
            <button type="button" className={range === 'short' ? 'active' : ''} aria-pressed={range === 'short'} title="Recent 25 bars" onClick={() => showRange('short')}>25</button>
            <button type="button" className={range === 'medium' ? 'active' : ''} aria-pressed={range === 'medium'} title="Recent 75 bars" onClick={() => showRange('medium')}>75</button>
            <button type="button" className={range === 'long' ? 'active' : ''} aria-pressed={range === 'long'} title="Recent 150 bars" onClick={() => showRange('long')}>150</button>
            <button type="button" className={range === 'all' ? 'active' : ''} aria-pressed={range === 'all'} onClick={() => showRange('all')}>All</button>
          </div>
        </div>
        <div className="chart-quick-actions">
          <button type="button" title="Zoom in" aria-label="Zoom in" onClick={() => zoom(0.8)}>+</button>
          <button type="button" title="Zoom out" aria-label="Zoom out" onClick={() => zoom(1.25)}>&minus;</button>
          <button type="button" className={magnet ? 'active' : ''} title="Snap crosshair to candles" aria-label="Snap crosshair" aria-pressed={magnet} onClick={() => setMagnet((value) => !value)}>Snap</button>
          <div className="indicator-menu" ref={indicatorMenu}>
            <button type="button" className={showIndicators ? 'active' : ''} aria-expanded={showIndicators} aria-haspopup="true" onClick={() => setShowIndicators((value) => !value)}>Indicators</button>
            {showIndicators && (
              <div className="indicator-panel" role="menu" aria-label="Chart indicators">
                <button type="button" role="menuitemcheckbox" aria-checked={showVolume} className={showVolume ? 'selected' : ''} onClick={() => setShowVolume((value) => !value)}><i className="overlay-swatch volume" /> Volume</button>
                <button type="button" role="menuitemcheckbox" aria-checked={showEma} disabled={!indicatorAvailability.ema} className={showEma ? 'selected' : ''} onClick={() => setShowEma((value) => !value)}><i className="overlay-swatch ema" /> EMA 20/50/200</button>
                <button type="button" role="menuitemcheckbox" aria-checked={showVwap} disabled={!indicatorAvailability.vwap} className={showVwap ? 'selected' : ''} onClick={() => setShowVwap((value) => !value)}><i className="overlay-swatch vwap" /> VWAP</button>
                <button type="button" role="menuitemcheckbox" aria-checked={showPatterns} className={showPatterns ? 'selected' : ''} onClick={() => setShowPatterns((value) => !value)}><i className="overlay-swatch signal" /> Pattern signals</button>
              </div>
            )}
          </div>
        </div>
      </div>
      <div className="chart-wrap">
        <div className="chart" ref={host} tabIndex={0} aria-label="Interactive price chart" onKeyDown={handleChartKey} />
        {shown && (
          <div className="chart-legend" aria-live="off">
            <span>O {fmtPrice(shown.open)}</span>
            <span>H {fmtPrice(shown.high)}</span>
            <span>L {fmtPrice(shown.low)}</span>
            <span className={shown.close >= shown.open ? 'tone-up' : 'tone-down'}>C {fmtPrice(shown.close)}</span>
            <span>Vol {fmtOi(shown.volume)}</span>
            {shownIndicator?.ema20 != null && <span className="indicator-blue">EMA20 {fmtPrice(shownIndicator.ema20)}</span>}
            {shownIndicator?.rsi14 != null && <span className={shownIndicator.rsi14 >= 70 ? 'tone-down' : shownIndicator.rsi14 <= 30 ? 'tone-up' : ''}>RSI {fmtRatio(shownIndicator.rsi14)}</span>}
            {shownIndicator?.atr14 != null && <span>ATR {fmtPrice(shownIndicator.atr14)}</span>}
            {!shown.complete && <span className="live-bar-label">Live / incomplete</span>}
          </div>
        )}
      </div>
      <a className="chart-attribution" href="https://www.tradingview.com/" target="_blank" rel="noopener noreferrer">
        Charting by TradingView Lightweight Charts™
      </a>
    </div>
  )
}
