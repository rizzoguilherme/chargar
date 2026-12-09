#cloud-config
# Dead-man switch: a VM se termina sozinha ao fim do TTL (__TTL_HORAS__ h).
package_update: true
packages: [at, tmux, git, build-essential, cmake, python3-venv, python3-pip, docker.io, jq]
write_files:
  - path: /usr/local/bin/lab-deadman.sh
    permissions: "0755"
    content: |
      #!/bin/bash
      # Aguarda o TTL e tenta terminar a instância por instance principal; reserva: desligar.
      sleep __TTL_SEGUNDOS__
      ID=$(curl -s -H "Authorization: Bearer Oracle" http://169.254.169.254/opc/v2/instance/id)
      /opt/oci-cli/bin/oci compute instance terminate --auth instance_principal \
        --instance-id "$ID" --preserve-boot-volume false --force || shutdown -h now
  - path: /etc/systemd/system/lab-deadman.service
    content: |
      [Unit]
      Description=Lab dead-man switch (TTL __TTL_HORAS__ h)
      After=network-online.target
      [Service]
      ExecStart=/usr/local/bin/lab-deadman.sh
      [Install]
      WantedBy=multi-user.target
runcmd:
  - python3 -m venv /opt/oci-cli && /opt/oci-cli/bin/pip install --quiet oci-cli
  - systemctl enable --now lab-deadman.service
  # reserva independente do IAM: desligar 1 h depois do TTL
  - echo "shutdown -h now" | at now + $(( __TTL_HORAS__ + 1 )) hours || true
