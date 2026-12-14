# Blog Agent web UI (Next.js standalone). Built on the host by `deploy/compose.sh build`.
# The browser calls the API on the same site (/api), so NEXT_PUBLIC_API_BASE is empty.
FROM node:24.24.0-alpine AS base
# pnpm version from "packageManager" in package.json.
RUN npm install -g pnpm@11.24.0 && npm cache clean --force
ENV NEXT_TELEMETRY_DISABLED=1

FROM base AS deps
WORKDIR /app
COPY package.json pnpm-lock.yaml pnpm-workspace.yaml ./
RUN pnpm install --frozen-lockfile

FROM base AS build
WORKDIR /app
COPY --from=deps /app/node_modules ./node_modules
COPY . .
ENV NEXT_PUBLIC_API_BASE=
RUN pnpm build

FROM node:24.24.0-alpine AS run
WORKDIR /app
ENV NODE_ENV=production \
    NEXT_TELEMETRY_DISABLED=1 \
    PORT=3000 \
    HOSTNAME=0.0.0.0
COPY --from=build --chown=node:node /app/.next/standalone ./
COPY --from=build --chown=node:node /app/.next/static ./.next/static
COPY --from=build --chown=node:node /app/public ./public
USER node
EXPOSE 3000
CMD ["node", "server.js"]
