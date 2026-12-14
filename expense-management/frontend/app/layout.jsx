import './styles.css';

export const metadata = { title: 'CoStaff Expenses', description: 'Private internal expense management' };

export default function RootLayout({ children }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
