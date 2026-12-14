FROM node:25-alpine
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci --omit=dev --ignore-scripts
COPY server_9898.js DevAssist420SGHv119.html offline_policy.js ./
COPY frontend/runtime ./frontend/runtime
COPY assets/sovereign-memory-vault.js ./assets/sovereign-memory-vault.js
ENV PORT=9898
ENV DASHBOARD_HOST=0.0.0.0
ENV DASHBOARD_ALLOW_NON_LOOPBACK=1
ENV DASHBOARD_UPSTREAM_HOST=node-bridge
ENV PORT_UNIFIED=9899
EXPOSE 9898
CMD ["node", "server_9898.js"]
