import {it,expect,vi,afterEach} from 'vitest';
import {render,screen,cleanup} from '@testing-library/react';
import App from '../App';
afterEach(()=>{cleanup();vi.unstubAllGlobals();});
for(const path of ['/','/direction'])it('opens the machine view (Accueil) from '+path,async()=>{
 vi.stubGlobal('fetch',vi.fn().mockRejectedValue(new Error('offline test')));
 window.history.replaceState({},'',path);
 render(<App/>);
 expect(await screen.findByTestId('home-view')).toBeTruthy();
 // 2026-12-09 (simplification): / and /direction land on the Accueil, « la machine en un coup d'œil ».
 // Was '/paper-live/market' (Terminal MEO); an unreadable source stays visible, never an empty machine.
 expect(window.location.pathname).toBe('/paper-live/overview');
});
