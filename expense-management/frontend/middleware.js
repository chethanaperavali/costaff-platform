import { NextResponse } from 'next/server';

export function middleware(request) {
  const { pathname } = request.nextUrl;
  const requestHost = request.headers.get('x-forwarded-host')?.split(',')[0].trim()
    ?? request.headers.get('host')
    ?? request.nextUrl.host;
  const protocol = request.headers.get('x-forwarded-proto')?.split(',')[0].trim()
    ?? request.nextUrl.protocol.replace(':', '');
  const hostname = new URL(`${protocol}://${requestHost}`).hostname.toLowerCase();
  if (hostname === 'expenses.costaffglobal.com' && pathname === '/') {
    return NextResponse.redirect(new URL('/expenses', `${protocol}://${requestHost}`));
  }

  if (
    pathname === '/expenses' || pathname.startsWith('/expenses/') ||
    pathname === '/account-setup' || pathname.startsWith('/account-setup/') || pathname === '/api' || pathname.startsWith('/api/')
  ) {
    return NextResponse.next();
  }

  return NextResponse.rewrite(new URL('/home.html', request.url));
}

export const config = {
  matcher: ['/((?!_next|assets/|images/|logos/|favicon.png|.*\\..*).*)'],
};
