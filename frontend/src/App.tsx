import { BrowserRouter, Routes, Route } from 'react-router-dom';
import QueryProvider from './app/providers';

function App() {
  return (
    <QueryProvider>
      <BrowserRouter>
        <Routes>
          <Route path="/" element={<div>Market Game</div>} />
        </Routes>
      </BrowserRouter>
    </QueryProvider>
  );
}

export default App;
