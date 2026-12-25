import { lazy, Suspense } from 'react'
import { createRoot } from 'react-dom/client'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom'
import '@fontsource-variable/anek-latin/wght.css'
import '@fontsource-variable/anek-malayalam/wght.css'
import './styles.css'
import { Loading, Toasts } from './components/ui'
import Shell from './components/Shell'

const Proof = lazy(() => import('./views/Proof')),
  Order = lazy(() => import('./views/Order')),
  Pay = lazy(() => import('./views/Pay')),
  Track = lazy(() => import('./views/Track')),
  Login = lazy(() => import('./views/Login')),
  Reset = lazy(() => import('./views/Login').then(m => ({ default: m.Reset })))
const Board = lazy(() => import('./views/Board')),
  Bulk = lazy(() => import('./views/Bulk')),
  Quotes = lazy(() => import('./views/Quotes'))
const RateCard = lazy(() => import('./views/RateCard')),
  Customers = lazy(() => import('./views/Customers')),
  Settings = lazy(() => import('./views/Settings'))

const qc = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: 5000 } } })

// Lets a phone install SignCraft and share files into it. It stores no pages.
if (import.meta.env.PROD) navigator.serviceWorker?.register('/sw.js').catch(() => {})

createRoot(document.getElementById('root')!).render(
  <QueryClientProvider client={qc}>
    <Toasts>
      <BrowserRouter>
        <Suspense fallback={<Loading />}>
          <Routes>
            <Route path="/proof/:token" element={<Proof />} />
            <Route path="/pay/:linkId" element={<Pay />} />
            <Route path="/order/:slug" element={<Order />} />
            <Route path="/track/:token" element={<Track />} />
            <Route path="/reset/:token" element={<Reset />} />
            <Route path="/login" element={<Login />} />
            <Route element={<Shell />}>
              <Route index element={<Board />} />
              <Route path="bulk" element={<Bulk />} />
              <Route path="quotes" element={<Quotes />} />
              <Route path="rates" element={<RateCard />} />
              <Route path="customers" element={<Customers />} />
              <Route path="settings" element={<Settings />} />
            </Route>
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
        </Suspense>
      </BrowserRouter>
    </Toasts>
  </QueryClientProvider>,
)
