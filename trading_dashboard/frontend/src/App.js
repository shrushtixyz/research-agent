import React from 'react';
import { BrowserRouter, Routes, Route } from 'react-router-dom';
import Dashboard from './pages/Dashboard';
import SectorView from './pages/SectorView';
import './App.css';

function App() {
  return (
    <BrowserRouter>
      <Routes>
        <Route path="/" element={<Dashboard />} />
        <Route path="/sector/:sector" element={<SectorView />} />
      </Routes>
    </BrowserRouter>
  );
}

export default App;
