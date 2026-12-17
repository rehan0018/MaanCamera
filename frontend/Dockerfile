# Multi-stage production build for MaanCamera Next.js frontend
FROM node:20-alpine AS deps
RUN apk add --no-cache libc6-compat && corepack enable
WORKDIR /app

COPY package.json pnpm-lock.yaml ./
RUN COREPACK_ENABLE_DOWNLOAD_PROMPT=0 pnpm install --frozen-lockfile

FROM node:20-alpine AS builder
RUN corepack enable
WORKDIR /app
COPY --from=deps /app/node_modules ./node_modules
COPY . .

ARG NEXT_PUBLIC_BACKEND_URL=http://localhost:8000/api/v1
ARG NEXT_PUBLIC_S3_URL=http://localhost:8333
ARG NEXT_PUBLIC_ENABLE_MOCK_PAYMENTS=false
ARG NEXT_PUBLIC_SMS_ENABLED=false
ENV NEXT_PUBLIC_BACKEND_URL=${NEXT_PUBLIC_BACKEND_URL}
ENV NEXT_PUBLIC_S3_URL=${NEXT_PUBLIC_S3_URL}
ENV NEXT_PUBLIC_ENABLE_MOCK_PAYMENTS=${NEXT_PUBLIC_ENABLE_MOCK_PAYMENTS}
ENV NEXT_PUBLIC_SMS_ENABLED=${NEXT_PUBLIC_SMS_ENABLED}
ENV NEXT_TELEMETRY_DISABLED=1
ENV NODE_ENV=production

RUN COREPACK_ENABLE_DOWNLOAD_PROMPT=0 pnpm run build

FROM node:20-alpine AS runner
WORKDIR /app

ENV NODE_ENV=production
ENV NEXT_TELEMETRY_DISABLED=1
ENV PORT=3000
ENV HOSTNAME="0.0.0.0"

RUN apk upgrade --no-cache && \
    rm -rf /usr/local/lib/node_modules/npm /usr/local/lib/node_modules/corepack \
           /usr/local/bin/npm /usr/local/bin/npx /usr/local/bin/corepack \
           /usr/local/bin/yarn /usr/local/bin/yarnpkg && \
    addgroup --system --gid 1001 nodejs && \
    adduser --system --uid 1001 nextjs

COPY --from=builder /app/public ./public
COPY --from=builder --chown=nextjs:nodejs /app/.next ./.next
COPY --from=builder /app/node_modules ./node_modules
COPY --from=builder /app/package.json ./package.json

USER nextjs

EXPOSE 3000

CMD ["./node_modules/.bin/next", "start"]
