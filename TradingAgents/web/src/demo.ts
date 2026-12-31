// "?demo=1" switches every screen to sample data and sticks for the browser session; "?demo=0" turns it off.
function initDemo(): boolean {
  const flag = new URLSearchParams(window.location.search).get('demo')
  if (flag === '1') sessionStorage.setItem('demo', '1')
  if (flag === '0') sessionStorage.removeItem('demo')
  return sessionStorage.getItem('demo') === '1'
}

export const DEMO = initDemo()
