/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{js,jsx}"],
  theme: {
    extend: {
      colors: {
        gg: {
          bg:      "#0A0A0F",
          bg2:     "#12121A",
          bg3:     "#1A1A26",
          border:  "#2A2A3A",
          red:     "#E53935",
          green:   "#00897B",
          amber:   "#F57C00",
          blue:    "#1565C0",
        },
      },
      fontFamily: {
        display: ["Syne", "sans-serif"],
        body:    ["DM Sans", "sans-serif"],
      },
    },
  },
  plugins: [],
};
