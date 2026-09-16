FROM node:22-alpine AS builder
# Pin pnpm so image builds are reproducible and do not silently adopt a new
# supply-chain policy or resolver before the committed lockfile is reviewed.
RUN corepack enable && corepack prepare pnpm@10.15.1 --activate
WORKDIR /app
COPY package.json pnpm-lock.yaml pnpm-workspace.yaml .npmrc ./
RUN pnpm install --frozen-lockfile
COPY . .
RUN pnpm run build

FROM nginx:alpine
COPY --from=builder /app/dist /usr/share/nginx/html
COPY nginx.conf /etc/nginx/conf.d/default.conf
# 不可变构建身份（AUD11-02）：frontend 也必须可被独立核验，
# 否则“当前 backend + 陈旧 frontend”的拼装包无法被拒绝。
ARG RELEASE_BUILD_COMMIT=development
RUN printf '%s\n' "${RELEASE_BUILD_COMMIT:-development}" > /usr/share/nginx/html/release_build_commit.txt
EXPOSE 80
CMD ["nginx", "-g", "daemon off;"]
