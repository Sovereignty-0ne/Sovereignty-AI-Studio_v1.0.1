FROM node:25-alpine
WORKDIR /app
COPY node-bridge/package.json node-bridge/package-lock.json ./node-bridge/
WORKDIR /app/node-bridge
RUN npm ci --omit=dev
WORKDIR /app
COPY node-bridge/server.js ./node-bridge/server.js
COPY backend/audit/scar_logger.js ./backend/audit/scar_logger.js
COPY backend/integration/session_proof.js ./backend/integration/session_proof.js
WORKDIR /app/node-bridge
ENV NODE_ENV=production
EXPOSE 9899
CMD ["node", "server.js"]
