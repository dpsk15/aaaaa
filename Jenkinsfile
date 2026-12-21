pipeline {
  agent any
  options { timestamps(); disableConcurrentBuilds() }
  environment {
    IMAGE = "${env.GHCR_IMAGE ?: 'ghcr.io/replace-me/ncp-cmp'}"
  }
  stages {
    stage('Checkout') {
      steps {
        checkout scm
        script { env.IMAGE_TAG = sh(script: 'git rev-parse --short=12 HEAD', returnStdout: true).trim() }
      }
    }
    stage('Verify and Build') {
      steps {
        sh 'python3 -m compileall -q app'
        sh 'docker build --pull -t ${IMAGE}:${IMAGE_TAG} .'
      }
    }
    stage('Push to GHCR') {
      steps {
        withCredentials([usernamePassword(credentialsId: 'ghcr-credentials', usernameVariable: 'GHCR_USER', passwordVariable: 'GHCR_TOKEN')]) {
          sh '''
            set +x
            printf '%s' "$GHCR_TOKEN" | docker login ghcr.io -u "$GHCR_USER" --password-stdin
            docker push "$IMAGE:$IMAGE_TAG"
            docker logout ghcr.io
          '''
        }
      }
    }
  }
  post { always { sh 'docker image rm -f ${IMAGE}:${IMAGE_TAG} 2>/dev/null || true' } }
}
