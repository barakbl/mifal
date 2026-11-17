// Placeholder — owned by the shell agent (providers, router, app shell, theme, palette).
import { BrowserRouter, Route, Routes } from 'react-router'
import EditorPage from '@/features/editor/EditorPage'
import FactoriesPage from '@/features/factories/FactoriesPage'

export default function App() {
  return (
    <BrowserRouter>
      <Routes>
        <Route path="/" element={<FactoriesPage />} />
        <Route path="/f/:name" element={<EditorPage />} />
      </Routes>
    </BrowserRouter>
  )
}
