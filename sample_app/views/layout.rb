# frozen_string_literal: true

require "phlex"
require_relative "../app_config"

module Views
  # Main HTML5 document shell shared by the Host and every feature.
  #
  #   render ::Views::Layout.new(title: "Chat") do
  #     h1 { "Hello" }
  #   end
  class Layout < Phlex::HTML
    # htmx is loaded from a CDN pinned to exact versions with Subresource
    # Integrity. When bumping a version, recompute its hash:
    #   curl -sL <url> | openssl dgst -sha384 -binary | openssl base64 -A
    HTMX_URL = "https://cdn.jsdelivr.net/npm/htmx.org@2.0.11/dist/htmx.min.js"
    HTMX_INTEGRITY = "sha384-2OatzQy1H+Zd/IIrjr1TcuDGqLXeHhbooAyJY1KdQMKnr4LZ22k31GBLdYKHmVjg"
    HTMX_SSE_URL = "https://cdn.jsdelivr.net/npm/htmx-ext-sse@2.2.4/dist/sse.min.js"
    HTMX_SSE_INTEGRITY = "sha384-A986SAtodyH8eg8x8irJnYUk7i9inVQqYigD6qZ9evobksGNIXfeFvDwLSHcp31N"

    def initialize(title:)
      @title = title
    end

    def view_template(&)
      doctype

      html(lang: "en") do
        head do
          meta(charset: "utf-8")
          meta(name: "viewport", content: "width=device-width, initial-scale=1")
          title { "#{@title} · #{AppConfig::NAME}" }
          link(rel: "stylesheet", href: "/assets/app.css")
          # Features::PWA adds <link rel="manifest" href="/manifest.json">.
          script(src: HTMX_URL, integrity: HTMX_INTEGRITY, crossorigin: "anonymous", defer: true)
          script(src: HTMX_SSE_URL, integrity: HTMX_SSE_INTEGRITY, crossorigin: "anonymous", defer: true)
        end

        body(class: "min-h-screen bg-white text-black antialiased", hx_ext: "sse") do
          main(
            class: "mx-auto flex max-w-3xl flex-col gap-4 p-4",
            hx_boost: "true",
            hx_swap: "innerHTML transition:true",
            &
          )
        end
      end
    end
  end
end
