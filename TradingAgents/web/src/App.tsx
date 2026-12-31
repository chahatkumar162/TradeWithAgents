import { Route, Routes } from 'react-router'
import { Layout } from './components/Layout.tsx'
import { Note } from './components/ui.tsx'
import { Agents } from './pages/Agents.tsx'
import { Alerts } from './pages/Alerts.tsx'
import { Derivatives, DerivativesIndex } from './pages/Derivatives.tsx'
import { InstrumentDetail } from './pages/InstrumentDetail.tsx'
import { Instruments } from './pages/Instruments.tsx'
import { Overview } from './pages/Overview.tsx'
import { Scoreboard } from './pages/Scoreboard.tsx'

export default function App() {
  return (
    <Routes>
      <Route element={<Layout />}>
        <Route index element={<Overview />} />
        <Route path="instruments" element={<Instruments />} />
        <Route path="instruments/:symbol" element={<InstrumentDetail />} />
        <Route path="derivatives" element={<DerivativesIndex />} />
        <Route path="derivatives/:symbol" element={<Derivatives />} />
        <Route path="alerts" element={<Alerts />} />
        <Route path="scoreboard" element={<Scoreboard />} />
        <Route path="agents" element={<Agents />} />
        <Route path="*" element={<Note>That page does not exist.</Note>} />
      </Route>
    </Routes>
  )
}
