import {it,expect,vi,afterEach} from 'vitest';
import {render,screen,cleanup} from '@testing-library/react';
import App from '../App';
afterEach(()=>{cleanup();vi.unstubAllGlobals();});
for(const path of ['/','/direction'])it('opens the Terminal MEO from '+path,async()=>{
 vi.stubGlobal('fetch',vi.fn().mockRejectedValue(new Error('offline test')));
 window.history.replaceState({},'',path);
 render(<App/>);
 expect(await screen.findByRole('heading',{name:'MEO'})).toBeTruthy();
 // 2026-12-08 (décision Mathieu): the Market domain is one block, the Terminal MEO.
 // Was '/paper-live/market/radar' (Scanner); preserved property: / and /direction land on Market.
 expect(window.location.pathname).toBe('/paper-live/market');
});
