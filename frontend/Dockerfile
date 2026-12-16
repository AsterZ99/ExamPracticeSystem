FROM node:22-alpine AS builder
# Pin pnpm so image builds are reproducible and do not silently adopt a new
# supply-chain policy or resolver before the committed lockfile is reviewed.
# 用 npm 安装固定版本（而非 corepack）：corepack 的 fetch 在部分受限网络下无法访问
# registry（报 "Error when performing the request to .../pnpm-*.tgz"），而 npm 走镜像源
# 稳定可用；版本仍钉死为 10.15.1，可复现性不变。可用 --build-arg NPM_REGISTRY 覆盖源。
ARG NPM_REGISTRY=https://registry.npmmirror.com
RUN npm install -g pnpm@10.15.1 --registry="${NPM_REGISTRY}"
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
