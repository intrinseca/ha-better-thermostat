FROM homeassistant/home-assistant:stable

# Ensure the config directories exist
RUN mkdir -p /config/custom_components /config/.storage

# Copy custom components into Home Assistant config directory
COPY custom_components/ /config/custom_components/

# Copy preloaded boilerplate test environment configuration, onboarding, and dashboard
COPY test_env/configuration.yaml /config/configuration.yaml
COPY test_env/test_dashboard.yaml /config/test_dashboard.yaml
COPY test_env/.storage/onboarding /config/.storage/onboarding

# Initialize user account programmatically during image build (generates default registries)
RUN hass --script auth -c /config add admin adminpassword

# Run Home Assistant momentarily during build to let it automatically generate and register the mock entities
RUN timeout 15 hass -c /config || true

# Copy and execute the test room setup script to dynamically inject mock entities into the registries
COPY test_env/setup_test_room.py /config/setup_test_room.py
RUN python3 /config/setup_test_room.py && rm /config/setup_test_room.py
