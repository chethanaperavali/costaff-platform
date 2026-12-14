const apiOrigin = process.env.EXPENSE_API_URL?.replace(/\/+$/, '');

const config = {
  async rewrites() {
    if (!apiOrigin) return [];
    return [
      {
        source: '/api/v1/:path*',
        destination: `${apiOrigin}/api/v1/:path*`,
      },
    ];
  },
};

export default config;
