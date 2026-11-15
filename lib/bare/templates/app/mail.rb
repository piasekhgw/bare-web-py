# frozen_string_literal: true

require "mail"
require_relative "app_config"

# Outgoing e-mail (e.g. password reset links from Features::Auth).
#   test:        kept in Mail::TestMailer.deliveries
#   development: printed to the server log
#   production:  sent over SMTP configured from ENV
case AppConfig.env
when "test"
  Mail.defaults { delivery_method :test }
when "production"
  Mail.defaults do
    delivery_method :smtp,
      address: ENV.fetch("SMTP_ADDRESS"),
      port: Integer(ENV.fetch("SMTP_PORT", "587")),
      user_name: ENV["SMTP_USERNAME"],
      password: ENV["SMTP_PASSWORD"],
      enable_starttls_auto: true
  end
else
  Mail.defaults { delivery_method :logger }
end
